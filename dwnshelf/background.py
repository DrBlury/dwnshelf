"""Cancellation-safe background work shared by the library and media player."""

import asyncio


async def join_cancelled_thread(task: asyncio.Task) -> None:
    """Drain a worker without letting a second cancellation detach its thread."""
    # Consume a late failure. The original cancellation or timeout takes priority.
    waiter = asyncio.gather(task, return_exceptions=True)
    interrupted = None
    while not waiter.done():
        try:
            await asyncio.shield(waiter)
        except asyncio.CancelledError as exc:
            interrupted = exc
    if interrupted is not None:
        raise interrupted


async def run_thread_job(function, /, *args, **kwargs):
    """Finish the current filesystem/DB operation before releasing its job."""
    task = asyncio.create_task(asyncio.to_thread(function, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Cancelling to_thread only cancels its waiter. Without this join a
        # requeued job can overlap the still-running destructive operation.
        await join_cancelled_thread(task)
        raise
