"""Handlers for the form test app. plume serve loads this file because it sits in the app folder."""

import asyncio

from plume.actions import Actions, Invalid, Render

actions = Actions()
store: list[str] = []


@actions.post("/send")
async def send(form, ctx):
    text = form.get("text", "").strip()
    if not text:
        return Invalid(messages=store, error="Write something first")
    if text == "boom":
        raise RuntimeError("handler failed on purpose")
    if text.startswith("slow"):
        await asyncio.sleep(0.6)
    store.append(text)
    return Render(messages=store)


@actions.post("/find")
async def find(form, ctx):
    q = form.get("q", "").strip()
    # shorter queries answer later than longer ones, so a stale reply would overwrite the newer one
    await asyncio.sleep(0.5 if len(q) < 3 else 0.05)
    return Render(found=q)


@actions.post("/archive")
def archive(form, ctx):
    store.clear()
    return Render(messages=store)


@actions.post("/c/{thread}/send")
def reply(form, ctx):
    return Render(sent=form.get("text", ""))
