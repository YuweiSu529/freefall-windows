"""Exploration without note commands, a desktop session, network or native OCR."""

import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from freefall.brain.exploration import Explorer, PaneHistory, repeated_motion
from freefall.brain.nav_vision import Pane
from freefall.commands import parse_line
from freefall.types import Frame


class Reader:
    blocked = False

    def read(self, frame):
        return frame.meta["labels"]

    def close(self):
        pass


def picture(step=0, labels=(), changes=()):
    image = Image.new("RGB", (500, 320), "white")
    draw = ImageDraw.Draw(image)
    for box, color in changes:
        draw.rectangle(box, fill=color)
    buf = BytesIO()
    image.save(buf, format="PNG")
    return Frame(buf.getvalue(), 500, 320, step, seq=step + 1, meta={"labels": list(labels)})


def machine(task="查看还有多少调休", cache=None):
    desktop = SimpleNamespace(exe="sample")
    exp = Explorer(reader=Reader(), scope=lambda: desktop, owns=lambda *_: True, cache=cache)
    exp.begin(task)
    return exp


def see(exp, frame):
    return asyncio.run(exp.observe(frame, "pixels"))


def test_similar_screens_form_a_loop_and_rollback_leaves_the_rejected_branch_in_the_graph():
    exp = machine()
    labels = [("返回", 30, 20, 70, 40), ("考勤管理", 0, 100, 60, 115)]
    states = []
    for i in range(4):
        changes = [((132, 22, 145, 37), "black" if i % 2 else "white")]
        if i:
            exp.posted(parse_line("click 43 110"), i - 0.2)
        states.append(see(exp, picture(i, labels, changes)))
    assert [v["state"] for v in states] == [1, 2, 1, 2]
    assert states[-1]["loop"] == 2 and states[-1]["visits"] == 2
    assert states[-1]["path"] == [1, 2]
    assert exp.back().raw == "click 50 30 left"
    assert exp.back() is None  # no repeated automatic click on the same dead end
    assert exp.views[0].branches == {"考勤管理": 2}


def test_same_layout_with_different_page_numbers_is_not_the_same_view():
    exp = machine()
    history = []
    for step, page in enumerate([1, 2, 3, 2]):
        if step:
            exp.posted(parse_line("click 440 290"), step - 0.1)
        tags = [(f"第{page}/3页", 295, 280, 340, 300), ("下一页", 422, 280, 470, 300)]
        history.append(see(exp, picture(step, tags)))
    assert history[-1]["seen_pages"] == [1, 2, 3]
    assert history[1]["state"] == history[3]["state"] != history[2]["state"]
    assert history[-1]["visits"] == 2


def test_pane_history_counts_real_revisits_and_stalls_separately():
    h = PaneHistory()
    box = (100, 0, 400, 300)
    top = Pane(box, 0, b"a", b"b", b"c")
    mid = Pane(box, .5, b"C", b"D", b"E")
    h.update(top, mid, 1)
    h.update(mid, top, -1)
    assert (h.reversals, h.revisits, h.stalls) == (1, 1, 0)
    h.update(top, top, -1)
    assert h.stalls == 1 and h.revisits == 1 and h.outcome == "no movement"


def test_sidebar_scroll_must_not_page_a_different_table():
    exp = machine()
    labels = [("第1/2页", 320, 270, 365, 295), ("下一页", 400, 270, 460, 295)]
    see(exp, picture(labels=labels))
    pane = Pane((0, 20, 140, 260), 1, b"sample", b"a", b"b")
    exp.image.pane = lambda x, y: pane
    exp.last_scroll = exp._pane_key(pane, (40, 100)), pane, PaneHistory()
    assert exp.redirect(parse_line("scroll 40 100 0 120")) is None


def test_repeated_branch_prompts_a_new_search_inside_the_sidebar_only():
    exp = machine()
    see(exp, picture())
    cmd = parse_line("click 40 100")
    exp.image.pane = lambda x, y: Pane((0, 20, 140, 260), 0, b"x", b"x", b"x")
    exp.current.visits = 2
    assert exp.redirect(cmd) is None
    exp.current.attempts.add((41, 102))
    corrected, reason = exp.redirect(cmd)
    assert corrected.raw == "scroll 40 100 0 240" and reason == "repeated_branch"
    exp.reader.blocked = True
    assert exp.redirect(cmd) is None


def test_repeated_scroll_in_wrong_direction_is_corrected_unless_a_user_constraint_applies():
    exp = machine()
    see(exp, picture())
    pane = Pane((100, 20, 470, 260), 0.4, b"x", b"x", b"x")
    exp.image.pane = lambda x, y: pane
    history = PaneHistory(direction=1, reversals=1, revisits=1)
    exp.last_scroll = exp._pane_key(pane, (340, 100)), pane, history
    cmd = parse_line("scroll 340 100 0 -120")
    assert exp.redirect(cmd)[0].args["dy"] == 120
    exp.posted(parse_line('type "not a browser navigation"'), 1)
    assert exp.redirect(cmd) is None


def test_explicit_url_navigation_clears_old_coordinates_without_disabling_lookup():
    exp = machine("登录 https://example.invalid/ 查询我的余额")
    see(exp, picture())
    exp.posted(parse_line("press ctrl+l"), 0.2)
    exp.posted(parse_line('type "https://example.invalid/"'), 0.3)
    exp.posted(parse_line("press return"), 0.4)
    assert not exp.views and exp.allow_recovery


def test_no_early_completion_from_a_qualified_row_when_there_are_unread_pages():
    exp = machine()
    see(exp, picture(labels=[("第1/3页", 310, 230, 380, 250)]))
    assert exp.page_warning("依据「调休申请时长」一行，结果是 18 小时")
    assert not exp.page_warning("依据「调休」一行，剩余 17.5 小时")
    exp.pages[exp.group].update([2, 3])
    assert not exp.page_warning("依据「调休申请时长」一行")


def test_return_to_previous_pane_only_carries_over_that_panes_own_history():
    exp = machine()
    see(exp, picture())
    left = Pane((0, 40, 125, 300), 0, b"a", b"b", b"c")
    right = Pane((150, 60, 490, 300), 0.45, b"x", b"y", b"z")
    exp.image.pane = lambda x, y: left if x < 125 else right
    exp.last_scroll = exp._pane_key(left, (50, 100)), left, PaneHistory(stalls=1)
    assert exp.redirect(parse_line("scroll 50 100 0 -120"))[0].args["dy"] == 120
    assert exp.redirect(parse_line("scroll 300 100 0 -120")) is None


def test_a_second_application_or_a_shifted_window_clears_the_view_graph():
    exp = machine()
    see(exp, picture())
    exp.posted(parse_line("click 20 15"), .01)
    exp.scope = lambda: SimpleNamespace(exe="other")
    result = see(exp, picture(1))
    assert result["previous"] is None and len(result["path"]) == 1
    assert exp.pending is None and exp.links == []


def test_a_refreshed_parent_must_not_teach_the_failed_detour(tmp_path):
    exp = machine(cache=tmp_path / "routes.sqlite")
    see(exp, picture(labels=[("报表查询", 20, 100, 75, 120)]))
    exp.posted(parse_line("click 50 110"), .1)
    see(exp, picture(1, [("返回", 20, 10, 70, 30), ("无结果", 100, 100, 155, 120)]))
    exp.posted(exp.back(), 1.1)
    see(exp, picture(2, [("报表查询", 20, 100, 75, 120), ("其他", 90, 120, 140, 140)]))
    assert not exp.links and len(exp.path) == 1 and "报表查询" in exp.current.branches
    assert exp.finish(True) == 0
    exp.close()


def test_remote_motion_needs_an_unchanged_target_and_contained_updates():
    box = (340, 10, 432, 50)
    frames = tuple(picture(i, changes=[(box, color)]) for i, color in enumerate(["red", "green", "blue"]))
    assert repeated_motion(frames, 50, 240)
    assert not repeated_motion(frames, 340, 42)
    revised = picture(3, changes=[(box, "blue"), ((110, 120, 115, 125), "black")])
    assert not repeated_motion((*frames[:2], revised), 50, 240)
    exp = machine()
    see(exp, frames[0])
    assert not exp.unrelated_motion(parse_line("press return"), frames)
    assert exp.unrelated_motion(parse_line("click 50 240"), frames)
    exp.reader.blocked = True
    assert not exp.unrelated_motion(parse_line("click 50 240"), frames)


@pytest.mark.parametrize("intent", ["查询后删除", "查看金额并提交", "查询但不要点击", "how much did I pay"])
def test_no_automatic_recovery_for_mixed_or_restricted_intent(intent):
    assert not machine(intent).allow_recovery
