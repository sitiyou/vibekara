import { checkScrubbing } from "./scrub.mjs";
// Exercise the shipped client against a real session. No notification bindings.
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { chromium } from "playwright-core";

const python = process.env.PYTHON || path.resolve("../.venv/bin/python");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "vk-studio-"));
const root = tmp + "/review";
const env = { ...process.env, KARA_REVIEW_ROOT: root, VIBEKARA_HOME: tmp };
function cli(name, ...args) {
  return JSON.parse(
    execFileSync(
      python,
      ["../kara-previwer/scripts/" + name + ".py", ...args],
      { env, encoding: "utf8" },
    ),
  );
}
let server, browser, page;
try {
  const audio = tmp + "/audio.wav",
    poster = tmp + "/poster.png";
  for (const [source, output] of [
    ["sine=duration=4", audio],
    ["color=c=0x27405b:s=320x180", poster],
  ])
    execFileSync("ffmpeg", [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      source,
      "-frames:v",
      "1",
      output,
    ]);
  const { manifest } = cli(
    "import_studio",
    "build/project.studio.json",
    tmp + "/song",
    "--audio",
    audio,
    "--background",
    poster,
  );
  // Never execute a user-supplied download in a test.
  assert.equal(
    fs.readFileSync(tmp + "/song/template.py", "utf8"),
    fs.readFileSync("../skills/vibekara-export/assets/template.py", "utf8"),
  );
  const { session } = cli("create_session", "Studio 验收", "--no-notify");
  server = spawn(
    python,
    [
      "-u",
      "-c",
      `
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from kara_previwer.server import ReviewServer
import os
with ThreadPoolExecutor(1) as pool, ReviewServer(Path(os.environ["KARA_REVIEW_ROOT"]), 0, pool) as http:
    print(http.server_port)
    http.serve_forever()
`,
    ],
    { env, cwd: "../kara-previwer", stdio: ["ignore", "pipe", "inherit"] },
  );
  const [port] = await once(createInterface({ input: server.stdout }), "line");
  cli("publish", session, manifest, "--base", "0", "--port", port);
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  });
  page = await browser.newPage();
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const url = "http://127.0.0.1:" + port + "/s/" + session + "/";
  await page.goto(url);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const ready = () =>
    page
      .locator(".status-strip")
      .getByText(/Wasm 实时预览/)
      .waitFor();
  await ready();
  await page.waitForFunction(
    () => document.querySelector("audio").readyState >= 2,
  );
  await checkScrubbing(page,"audio","media-time-range");
  await page.locator(".lyric-line").first().click();
  await page.waitForFunction(() => {
    const audio = document.querySelector("audio");
    return !audio.seeking && Math.abs(audio.currentTime - 1) < 0.001;
  });
  await button("逐音换色").click();
  const highlight = (expected) =>
    page.waitForFunction(
      (value) =>
        JSON.parse(document.querySelector("canvas[data-values]").dataset.values)
          .highlight === value,
      expected,
    );
  await highlight("switch");
  await button("切换 A/B 对照").click();
  await highlight("wipe");
  assert.ok(await button("采用这版").isDisabled());
  await button("切换 A/B 对照").click();
  await highlight("switch");
  await button("截帧提意见").click();
  await page.locator('[role="dialog"] img').click();
  await page.getByLabel("本帧意见").fill("测试标记");
  await button("加入本轮意见").click();
  await page.getByLabel("修改意见").fill("字号改到 84");
  await page.route("**/state?after=*", (route) => route.abort());
  await page.getByText(/评审服务连接中断/).waitFor();
  assert.ok(await button("提交修改意见").isDisabled());
  await page.unroute("**/state?after=*");
  await page
    .locator(".status-strip")
    .getByText(/实时预览/)
    .waitFor();
  assert.equal(await page.getByLabel("修改意见").inputValue(), "字号改到 84");
  await button("提交修改意见").click();
  await page
    .getByText(/意见已保存/)
    .first()
    .waitFor();
  const [feedback] = cli("pending_events", session);
  assert.equal(feedback.note, "字号改到 84");
  assert.equal(feedback.frames[0].marks[0].type, "point");
  assert.equal(feedback.frames[0].note, "测试标记");
  cli("claim_feedback", session, feedback.token);
  fs.writeFileSync(
    tmp + "/patch.json",
    JSON.stringify({ values: { size: 84 } }),
  );
  cli(
    "revise",
    session,
    tmp + "/patch.json",
    "--base",
    "1",
    "--feedback",
    feedback.token,
    "--port",
    port,
  );
  await page.getByText("第 2 版", { exact: true }).first().waitFor();
  await ready();
  await page.reload();
  await ready();
  await page.locator(".roll-marker").first().waitFor();
  await page.screenshot({ path: "build/review.png" });
  await button("采用这版").click();
  await page.locator(".accepted-pill").waitFor();
  assert.equal(cli("session_state", session).saved.values.size, 84);
  cli("snapshot", session, tmp + "/approved");
  cli("rebuild_hook", tmp + "/approved", tmp + "/lyrics.hook");
  assert.match(fs.readFileSync(tmp + "/lyrics.hook", "utf8"), /^\/\/!TEXTURE/);
  assert.deepEqual(errors, []);
  console.log(
    "Studio draft → review → annotation → feedback → revision → approval → Hook passed",
  );
} catch (e) {
  if (page)
    console.error((await page.locator("body").innerText()).slice(0, 1000));
  throw e;
} finally {
  await browser?.close();
  if (server && server.exitCode === null) {
    const exit = once(server, "exit");
    server.kill();
    await exit;
  }
  fs.rmSync(tmp, { force: true, recursive: true });
}
