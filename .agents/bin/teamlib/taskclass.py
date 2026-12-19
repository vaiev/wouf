"""Two `team task` subcommands that change one field of a task through the records, each as one task.created event
holding only that field: the partial upsert `team state import` already writes for a rename, which the store folds into
the task's row. Nothing new for the store, the projections or stats to learn; a store without the event reads as before.

team task class T CLASS: give a task whose store record has no class (made before task classes existed) its class,
once; stats.task_classes reads the class of every task.created. The review floor never drops: the class must require
at least the reviews the store assumes for a classless task (class_options(.., "standard")).

team task title T TITLE: give a task a new title, checked as `team task new` checks one (state.field); the same title
is refused, so a repeat is no silent extra event. The class, status, owner and the rest of the row stay as they are.

A leaf: state.do_task hands the arguments over; each reaches the other at call time."""

from __future__ import annotations

import importlib

from teamlib import core, flow
from teamlib.core import config, die, visible

FLOOR = "standard"


def do_class(args: list[str], usage: str) -> int:
    state = importlib.import_module("teamlib.state")  # a leaf never imports another leaf by name
    positional, _ = state.parse(args, usage)
    if len(positional) != 2:
        die(usage)
    task, klass = state.need(state.task_id, positional[0]), positional[1]

    def prepare(snap):
        have = state.known_task(snap, task).get("class")
        if have:
            die(f"{task} already has the class {have}; a class is given once")
        classes = core.known_classes()
        if klass not in classes:
            die(f"class {klass!r} is not one of {', '.join(classes)}")
        ini, floor = config(), flow.class_options(config(), FLOOR)["reviews"]
        if flow.class_options(ini, klass)["reviews"] < floor:
            die(f"class {klass} requires fewer reviews than {FLOOR} ({floor}), which the store assumes for a task "
                f"without a class; the review floor does not drop")
        return [("task.created", "lead", task, {"class": klass})], f"{task} class {klass}"
    return state.transact(prepare)


def do_title(args: list[str], usage: str) -> int:
    state = importlib.import_module("teamlib.state")  # a leaf never imports another leaf by name
    positional, _ = state.parse(args, usage)
    if len(positional) != 2:
        die(usage)
    task, title = state.need(state.task_id, positional[0]), state.need(state.field, "title", positional[1])

    def prepare(snap):
        if state.known_task(snap, task).get("title") == title:
            die(f'{task} already has the title "{visible(title)}"')
        return [("task.created", "lead", task, {"title": title})], f"{task} title {visible(title)}"
    return state.transact(prepare)
