import { checkScrubbing } from "./scrub.mjs";
// Exercise the project server against an isolated song directory.
import assert from "node:assert/strict";
import { spawn, execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createInterface } from "node:readline";
import { once } from "node:events";
import { chromium } from "playwright-core";

const python = process.env.PYTHON || path.resolve("../.venv/bin/python");
const root = fs.mkdtempSync(path.join(os.tmpdir(), "studio-project-"));
const script = path.resolve("../scripts/studio.py");
const source = fs.readFileSync(
  "../skills/vibekara-export/assets/template.py",
  "utf8",
);
const base = path.join(root, "song");
let server, browser, page;
try {
  for (const dir of ["media", "fonts"])
    fs.mkdirSync(path.join(base, dir), { recursive: true });
  fs.copyFileSync("tests/example.nto", base + "/song.nto");
  fs.copyFileSync(
    "../../kara-templater/tests/fonts/DejaVuSans.ttf",
    base + "/fonts/test.ttf",
  );
  for (const [input, out] of [
    ["sine=duration=4", "origin.wav"],
    ["color=c=0x27405b:s=320x180", "cover.png"],
  ]) {
    execFileSync("ffmpeg", [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      input,
      "-frames:v",
      "1",
      base + "/media/" + out,
    ]);
  }
  const env = {
    ...process.env,
    VIBEKARA_HOME: root,
    KARA_REVIEW_ROOT: root + "/review",
  };
  server = spawn(python, [script, base, "--no-open"], {
    env,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const [url] = await once(createInterface({ input: server.stdout }), "line");
  const req = (name, params) => fetch(url + name, params);
  assert.equal((await req("template.py")).status, 404);
  assert.equal(
    (
      await req("save", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Origin: "https://unrelated.invalid",
        },
        body: "{}",
      })
    ).status,
    403,
  );
  assert.equal(
    (await req("media/origin.wav", { headers: { Range: "bytes=0-15" } }))
      .status,
    206,
  );
  browser = await chromium.launch({
    executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
    headless: true,
    args: ["--enable-unsafe-swiftshader"],
  });
  page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  const click = (name) =>
    page.getByRole("button", { name, exact: true }).click();
  const status = async (text) =>
    page.waitForFunction(
      (t) => document.querySelector("#status")?.textContent.includes(t),
      text,
    );
  await page.goto(url);
  await status("字体已注册");
  await page.selectOption("#registered", "DejaVu Sans");
  await page.keyboard.press("Control+s");
  await status("已保存到歌曲目录");
  assert.equal(fs.readFileSync(base + "/template.py", "utf8"), source);
  await page.reload();
  await status("预览已更新");
  await checkScrubbing(page,"video","#seek");
  await page.locator(".pitch-note").first().click();
  await page.getByText("音符 · 只读").waitFor();
  await page.waitForFunction(() => !document.querySelector("video").seeking);
  await click("截帧批注");
  await page.locator('[role="dialog"] img').click();
  await page.getByLabel("本帧意见").fill("调亮");
  await click("加入本轮意见");
  await page.getByLabel("工程意见").fill("颜色");
  await click("提交到工程");
  await status("意见已写入工程");
  const [item] = (await (await req("version")).json()).items;
  assert.equal(item.count, 1);
  await page.locator(".roll-marker").click();
  await page.getByAltText("历史截帧").waitFor();
  fs.writeFileSync(root + "/change.py", source + "\n# proposed\n");
  execFileSync(
    python,
    [script, base, "--suggest", root + "/change.py", "--feedback", item.id],
    { env },
  );
  await click("查看差异");
  await page.getByText("+# proposed", { exact: true }).waitFor();
  await click("载入草稿");
  assert.equal(fs.readFileSync(base + "/template.py", "utf8"), source);
  await page.keyboard.press("Control+s");
  await status("已保存到歌曲目录");
  assert.match(fs.readFileSync(base + "/template.py", "utf8"), /proposed/);
  await click("历史");
  await page.locator(".history-stack .asset").first().click();
  await click("载入草稿");
  fs.writeFileSync(base + "/template.py", "# external edit");
  await page.keyboard.press("Control+s");
  await status("磁盘工程已变化");
  assert.equal(
    fs.readFileSync(base + "/template.py", "utf8"),
    "# external edit",
  );
  assert.deepEqual(errors, []);
  console.log(
    "Project save, reload, media ranges, frame feedback, suggestion diff, history and external conflict passed",
  );
} catch (e) {
  if (page)
    console.error((await page.locator("body").innerText()).slice(0, 700));
  throw e;
} finally {
  await browser?.close();
  if (server && server.exitCode === null) {
    const exit = once(server, "exit");
    server.kill();
    await exit;
  }
  fs.rmSync(root, { recursive: true, force: true });
}
