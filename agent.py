import asyncio
import os
import threading

from dotenv import load_dotenv
from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    MetadataContent,
    TextContent,
    chat_protocol_spec,
)

from core.chat import ChatService
from core.scheduler import start_scheduler, stop_scheduler

# HTTP API surface (FastAPI) runs in a sidecar thread on its own port so the
# uAgents server (port 8001) stays untouched. Override with SIGNALPING_API_PORT
# / SIGNALPING_API_HOST; set SIGNALPING_API_PORT=0 to disable the sidecar.
API_HOST = os.environ.get("SIGNALPING_API_HOST", "0.0.0.0")
API_PORT = int(os.environ.get("SIGNALPING_API_PORT", "8002"))
_api_thread: threading.Thread | None = None


def start_api_sidecar() -> threading.Thread | None:
    """Start the FastAPI app in a daemon thread; None when disabled."""
    global _api_thread
    if _api_thread is not None and _api_thread.is_alive():
        return _api_thread
    if API_PORT == 0:
        return None
    import uvicorn

    from api import app as fastapi_app

    def _run() -> None:
        uvicorn.run(fastapi_app, host=API_HOST, port=API_PORT, log_level="warning")

    _api_thread = threading.Thread(target=_run, name="signalping-api", daemon=True)
    _api_thread.start()
    return _api_thread


load_dotenv()
seed = os.environ["AGENT_SEED"]

agent = Agent(
    name="SignalPing Agent",
    seed=seed,
    port=8001,
    mailbox=True,
    publish_agent_details=True,
)

protocol = Protocol(spec=chat_protocol_spec)
chat_service = ChatService()


@agent.on_event("startup")
async def on_startup(ctx: Context):
    try:
        start_scheduler()
        ctx.logger.info("background scheduler started")
    except Exception:
        ctx.logger.exception("failed to start background scheduler")


@agent.on_event("shutdown")
async def on_shutdown(ctx: Context):
    stop_scheduler()


@protocol.on_message(ChatMessage)
async def handle_message(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id))
    text = "".join(i.text for i in msg.content if isinstance(i, TextContent))
    ctx.logger.info(f"received: {text!r} from {sender}")
    # Offload synchronous DB / on-demand collection work off the event loop.
    turn = await asyncio.to_thread(chat_service.handle_turn, sender, text)
    content = [TextContent(type="text", text=turn.text)]
    if turn.card:
        # Card message: keep the session open so button clicks come back here.
        content.append(MetadataContent(type="metadata", metadata=turn.card))
    else:
        content.append(EndSessionContent(type="end-session"))
    await ctx.send(sender, ChatMessage(content=content))
    ctx.logger.info(f"sent: {turn.text[:160]!r} card={bool(turn.card)} to {sender}")


@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(protocol, publish_manifest=True)

if __name__ == "__main__":
    start_api_sidecar()
    agent.run()
