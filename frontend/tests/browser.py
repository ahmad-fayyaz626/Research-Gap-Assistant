"""Run with PYTHONPATH=src;tests after npm run build. No external services."""
from contextlib import closing
import json
from pathlib import Path
from socket import socket
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import patch

from playwright.sync_api import sync_playwright
import uvicorn

from research_gap.dashboard.__main__ import create_app
from research_gap.dashboard.runs import Run, Workspace
from test_dashboard import discovery

release = Event()
calls = []


def simulate(run, name, *args):
    run.update(stage=name)
    calls.append(name)
    if name == "discovery":
        discovery(run, ask=len(calls) == 1)
    elif name == "gaps":
        assert release.wait(50)
        (run.folder/"gaps.json").write_text(json.dumps({
            **run.ids.model_dump(), "verdict": "insufficient_evidence", "gaps": {"candidates": []}}))


with TemporaryDirectory() as tmp, patch.object(Run, "invoke", simulate), closing(socket()) as sock:
    sock.bind(("127.0.0.1", 0))
    workspace = Workspace(Path(tmp))
    server = uvicorn.Server(uvicorn.Config(create_app(workspace), log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets":[sock]}, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 10
        while not server.started:
            assert monotonic() < deadline
            sleep(.05)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.set_default_timeout(15000)
            page.goto("http://127.0.0.1:" + str(sock.getsockname()[1]))
            page.locator(".examples button").first.click()
            page.locator(".composer .primary").click()
            page.get_by_text("Which dataset?").wait_for()
            page.locator("form input").fill("Natural Questions")
            page.get_by_text("Continue",exact=True).click()
            page.wait_for_selector(".spot")
            page.reload()
            page.wait_for_selector(".spot")
            page.wait_for_selector(".atlas")
            assert "core:1" in page.locator(".mapFact").inner_text()
            page.emulate_media(reduced_motion="reduce")
            assert page.locator(".ping").evaluate("el => getComputedStyle(el).animationName") == "none"
            page.get_by_label("Expand graph").click()
            page.get_by_role("dialog", name="Expanded research map").wait_for()
            page.keyboard.press("Escape")
            page.get_by_label("Expand graph").click()
            page.get_by_label("Compact graph").click()
            assert page.locator(".spot h3").inner_text() == "<script>alert(1)</script>"
            page.locator(".paper summary").click()
            assert page.locator(".paper a").count() == 0
            page.get_by_role("button",name="Pause preview").click()
            page.get_by_role("button",name="Save paper").first.click()
            release.set()
            page.wait_for_selector(".verdict")
            page.get_by_text("Saved papers",exact=False).first.click()
            page.wait_for_selector(".paper")
            assert calls == ["discovery","discovery","gaps"], calls
            assert not errors, errors
            browser.close()
            print("PASS: submit, clarify, progress, reload, unsafe content, preview, bookmark and empty result")
    finally:
        release.set()
        workspace.pool.shutdown()
        server.should_exit = True
        thread.join(5)
