from __future__ import annotations

import asyncio

import pytest

from verity.interop import InteropError, PythonTaskScope


def test_task_scope_waits_for_children_before_exit():
    async def scenario():
        completed = []

        async def child(value):
            await asyncio.sleep(0)
            completed.append(value)
            return value

        async with PythonTaskScope() as scope:
            first = scope.create_task(child(1))
            second = scope.create_task(child(2))
        assert first.result() == 1
        assert second.result() == 2
        assert completed == [1, 2]

    asyncio.run(scenario())


def test_task_scope_cancels_siblings_when_a_child_fails():
    async def scenario():
        cancelled = asyncio.Event()

        async def waiting():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def failing():
            await asyncio.sleep(0)
            raise ValueError("child failure")

        with pytest.raises(ExceptionGroup):
            async with PythonTaskScope() as scope:
                scope.create_task(waiting())
                scope.create_task(failing())
        assert cancelled.is_set()

    asyncio.run(scenario())


def test_task_scope_rejects_detached_and_repeated_use():
    async def scenario():
        scope = PythonTaskScope()
        with pytest.raises(InteropError, match="not active"):
            scope.create_task(asyncio.sleep(0))
        async with scope:
            scope.create_task(asyncio.sleep(0))
        with pytest.raises(InteropError, match="more than once"):
            await scope.__aenter__()

    asyncio.run(scenario())


def test_task_scope_explicit_cancellation_is_propagated():
    async def scenario():
        cancelled = asyncio.Event()

        async def waiting():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async with PythonTaskScope() as scope:
            scope.create_task(waiting())
            await asyncio.sleep(0)
            scope.cancel()
        assert cancelled.is_set()

    asyncio.run(scenario())
