import asyncio
import os

from dotenv import load_dotenv
from uagents import Agent, Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    EndSessionContent,
    TextContent,
    chat_protocol_spec,
)

from core.chat import ChatService
from core.scheduler import start_scheduler, stop_scheduler

load_dotenv()
seed = os.environ["AGENT_SEED"]

agent = Agent(
    name="signalping",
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
    reply = await asyncio.to_thread(chat_service.handle, sender, text)
    await ctx.send(sender, ChatMessage(content=[
        TextContent(type="text", text=reply),
        EndSessionContent(type="end-session"),
    ]))
    ctx.logger.info(f"sent: {reply[:160]!r} to {sender}")


@protocol.on_message(ChatAcknowledgement)
async def handle_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    pass


agent.include(protocol, publish_manifest=True)

if __name__ == "__main__":
    agent.run()
