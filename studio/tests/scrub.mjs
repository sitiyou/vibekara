import assert from "node:assert/strict";

// The fixtures use audio + still cover. Drag both controls consecutively to
// include the focus change from the range input to the piano roll.
export async function checkScrubbing(page, media, range) {
  const clock = page.locator(media).first();
  const stage = page.locator(".screen canvas").first();
  const full = await stage.evaluate((el) => el.width);
  for (const selector of [range, ".roll-ruler"]) {
    const box = await page.locator(selector).boundingBox();
    const move = (x) =>
      page.mouse.move(box.x + box.width * x, box.y + box.height / 2);
    const start = await clock.evaluate((el) => el.currentTime);
    await move(0.25);
    await page.mouse.down();
    await move(0.72);
    await page.waitForFunction(
      () =>
        document.querySelector(".screen canvas").width === 640 &&
        parseFloat(document.querySelector(".roll-head").style.left) > 70,
    );
    assert.equal(await clock.evaluate((el) => el.currentTime), start);
    await page.mouse.up();
    await page.waitForFunction(
      ({ media, full }) => {
        const el = document.querySelector(media);
        return (
          el.paused &&
          !el.seeking &&
          Math.abs(el.currentTime / el.duration - 0.72) < 0.03 &&
          document.querySelector(".screen canvas").width === full
        );
      },
      { media, full },
    );
  }
}
