// Static-only integration test. The HTTP server exposes only files in dist/.
import assert from "node:assert/strict";
import fs from "node:fs";
import { createServer } from "node:http";
import path from "node:path";
import { chromium } from "playwright-core";

const types = {
  ".js": "text/javascript",
  ".mjs": "text/javascript",
  ".html": "text/html",
  ".wasm": "application/wasm",
  ".css": "text/css",
};
const unexpected = [];
const server = createServer((req, res) => {
  const name = req.url === "/" ? "index.html" : req.url.slice(1);
  if (
    req.method !== "GET" ||
    !/^(ui\/)?[\w.-]+$/.test(name) ||
    !fs.existsSync("dist/" + name)
  ) {
    unexpected.push(req.url);
    res.writeHead(404).end();
    return;
  }
  res.setHeader(
    "content-type",
    types[path.extname(name)] || "application/octet-stream",
  );
  fs.createReadStream("dist/" + name).pipe(res);
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const origin = "http://127.0.0.1:" + server.address().port;
const local = process.env.LOCAL_FONTS === "1";
const browser = await chromium.launch({
  headless: process.env.HEADED !== "1",
  executablePath: process.env.CHROMIUM || "/usr/bin/chromium",
  args: ["--enable-unsafe-swiftshader"],
});
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(15000);
  page.on("pageerror", (e) => unexpected.push(e.message));
  await page.context().route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin)
      return route.continue();
    unexpected.push(route.request().url());
    return route.abort();
  });
  await page.goto(origin);
  const status = page.locator("#status");
  async function success(text) {
    await page.waitForFunction((expected) => {
      const s = document.querySelector("#status");
      return s.textContent.includes(expected) || s.classList.contains("error");
    }, text);
    assert.ok(
      (await status.innerText()).includes(text),
      await status.innerText(),
    );
  }
  const start = Date.now();
  if (local) {
    const cdp = await page.context().newCDPSession(page);
    const { targetInfo } = await cdp.send("Target.getTargetInfo");
    assert.ok(targetInfo.browserContextId);
    await cdp.send("Browser.grantPermissions", {
      browserContextId: targetInfo.browserContextId,
      permissions: ["localFonts"],
      origin,
    });
    assert.equal(
      await page.evaluate(async () => {
        const permission = await navigator.permissions.query({
          name: "local-fonts",
        });
        return permission.state;
      }),
      "granted",
      "Local font permission must be granted before opening the picker",
    );
    await page.click("#local");
    await page.selectOption("#installed", { label: "DejaVu Sans" });
  } else {
    await page.setInputFiles(
      "#font",
      "../../kara-templater/tests/fonts/DejaVuSans.ttf",
    );
  }
  await success("字体已注册");
  console.log("Worker + fonts (ms)", Date.now() - start);
  async function song(name, contents) {
    await page.setInputFiles("#song", {
      name,
      mimeType: "application/octet-stream",
      buffer: Buffer.from(contents),
    });
  }
  await song("song.nto", fs.readFileSync("tests/example.nto"));
  await page.locator(".pitch-note").first().waitFor();
  assert.ok((await page.locator(".roll-ruler").boundingBox()).height >= 20);
  assert.equal(
    (await page.locator(".keys").boundingBox()).y,
    (await page.locator(".pitches").boundingBox()).y,
  );
  await page.locator(".lyric-line").first().click();
  assert.equal(Number(await page.inputValue("#seek")), 1);
  await page.getByLabel("放大时间轴").click();
  assert.ok(await page.getByLabel("缩小时间轴").isEnabled());
  await page.getByLabel("循环这句").click();
  await page.click("#play");
  await page.waitForFunction(
    () => Number(document.querySelector("#seek").value) > 1.4,
  );
  await page.waitForFunction(
    () => Number(document.querySelector("#seek").value) < 1.3,
  );
  await page.click("#play");
  await page.getByLabel("循环这句").click();
  const source = fs.readFileSync(
    "../skills/vibekara-export/assets/template.py",
    "utf8",
  );
  const tab = (name) => page.getByRole("button", { name, exact: true }).click();
  async function edit(text) {
    await tab("模板");
    await page.locator(".cm-content").focus();
    await page.keyboard.press("Control+a");
    await page.keyboard.insertText(text);
    await tab("工程");
  }
  await edit(
    source.replace(
      "    return scene",
      `    assert abs(document.lyric_sources[0].start - 0.9) < 1e-6
    return scene`,
    ),
  );
  await page.click("#build");
  await success("预览已更新");
  assert.ok(await page.isVisible("canvas"));
  console.log("First visible preview (ms)", Date.now() - start);
  const download = page.waitForEvent("download");
  await page.click("#export");
  await success("已导出");
  fs.mkdirSync("build", { recursive: true });
  await (await download).saveAs("build/preview.hook");
  assert.match(fs.readFileSync("build/preview.hook", "utf8"), /^\/\/!TEXTURE/);
  await edit(source);
  const saved = page.waitForEvent("download");
  await page.click('[title="保存工程"]');
  await (await saved).saveAs("build/project.studio.json");
  await page.setInputFiles("#open", "build/project.studio.json");
  await success("工程已打开");
  assert.ok(await page.isHidden("canvas"));
  await page.setInputFiles(
    "#font",
    "../../kara-templater/tests/fonts/DejaVuSans.ttf",
  );
  await success("字体已注册");
  await page.click("#build");
  await success("预览已更新");
  await tab("样式");
  await page.getByText("连续扫色", { exact: true }).waitFor();
  await tab("逐音换色");
  await success("预览已更新");
  const before = await page.inputValue("#seek");
  await tab("切换 A/B 对照");
  assert.equal(await page.inputValue("#seek"), before);
  await tab("切换 A/B 对照");
  assert.equal(
    JSON.parse(await page.inputValue("#values")).highlight,
    "switch",
  );
  await page.click("#play");
  await page.waitForTimeout(100);
  await page.click("#play");
  await page.screenshot({ path: "build/web.png" });
  assert.ok(
    await page.locator("canvas").evaluate((canvas) => {
      const gl = canvas.getContext("webgl2");
      return !!gl;
    }),
  );
  await tab("工程");
  await song(
    "song.ass",
    "[Script Info]\nPlayResX: 1280\nPlayResY: 720\n[Events]\nFormat: Start, End, Text\nDialogue: 0:00:01.00,0:00:03.00,{\\k200}Hello\n",
  );
  await page.click("#build");
  await success("预览已更新");
  await song(
    "song.json",
    JSON.stringify({
      lines: [
        {
          id: "line",
          start: 1,
          end: 3,
          text: "A",
          units: [{ start: 0, end: 1, segments: [{ start: 1, end: 3 }] }],
        },
      ],
    }),
  );
  await edit(
    source.replace(
      "    return scene",
      `    from kara_templater import LyricSpan, GlyphBinding, resolve_font
    span = LyricSpan("line")
    assert resolve_font(values["font"])["registered"]
    assert scene.measure(main, {"a": span})["a"].body
    assert scene.layout().tracks
    visited = []
    def callback(ctx):
        visited.append(ctx.target)
        return ()
    scene = Scene().add(replace(main, bindings=(GlyphBinding(span, callback),)))
    portable, fonts = scene.export_portable()
    assert visited and fonts
    return scene`,
    ),
  );
  await page.click("#build");
  await success("预览已更新");
  await tab("样式");
  if (process.env.STRESS === "1") {
    const then = Date.now();
    await page.setInputFiles(
      "#font",
      "../../kara-templater/tests/fonts/DejaVuSans-Oblique.ttf",
    );
    await success("字体已注册");
    for (let i = 0; i < 20; i++) {
      await page.fill(
        "#values",
        JSON.stringify({
          font: i % 2 ? "DejaVu Sans" : "DejaVuSans-Oblique",
          size: 65 + i,
        }),
      );
      await page.click("#build");
      await success("预览已更新");
    }
    console.log("20 font + size changes (ms)", Date.now() - then);
  }
  await page.fill("#values", '{"font":"Not registered"}');
  await page.click("#build");
  await page.waitForSelector("#status.error");
  assert.match(await status.innerText(), /unregistered font/);
  assert.ok(await page.isVisible("canvas"));
  await page.getByText("上次成功预览").waitFor();
  await tab("模板");
  for (const [entry, code] of [
    [
      "song",
      fs
        .readFileSync("../../kara-templater/examples/basic_wipe.py", "utf8")
        .replace('font="sans-serif"', 'font="DejaVu Sans"'),
    ],
    [
      "fixed",
      "from kara_templater import Scene, PathDraw, VectorPath\ndef build():\n    return Scene().add(PathDraw(VectorPath.circle(10), 0, 2))",
    ],
  ]) {
    await page.selectOption("#entry", entry);
    await page.setInputFiles("#template", {
      name: "example.py",
      mimeType: "text/plain",
      buffer: Buffer.from(code),
    });
    await success(entry === "song" ? "已导入" : "固定示例");
    await page.click("#build");
    await success("预览已更新");
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: "build/narrow.png" });
  assert.deepEqual(unexpected, []);
  console.log(
    "Static Pyodide, NTO, ASS, JSON, measurements, callbacks and Hook passed",
  );
} finally {
  await browser.close();
  server.close();
}
