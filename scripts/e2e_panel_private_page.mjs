// The browser part of e2e_panel_private.py: node e2e_panel_private_page.mjs URL [FOLDER]
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)("playwright");
const [url, shots] = process.argv.slice(2);
const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: "zh-TW", deviceScaleFactor: 2, hasTouch: true });
const page = await context.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text()));
const cdp = await context.newCDPSession(page);
await cdp.send("WebAuthn.enable");
await cdp.send("WebAuthn.addVirtualAuthenticator", { options: { protocol: "ctap2", ctap2Version: "ctap2_1", transport: "internal", hasResidentKey: true, hasUserVerification: true, hasPrf: true, isUserVerified: true, automaticPresenceSimulation: true } });

const PIN = "246813";
const pic = (name) => shots && page.screenshot({ path: `${shots}/${name}.png` });
const tap = (name) => page.getByRole("button", { name, exact: true }).click();
const say = async (text) => {
  await page.locator("#say").fill(text);
  await page.locator("#send").click();
};
const answers = (n) => page.waitForFunction((n) => document.querySelectorAll("#talk .them").length >= n && document.querySelector("#send").dataset.act === "send", n);
const inside = () => page.locator("#dock").waitFor({ state: "visible" });
let failed = 0;
async function check(name, act) {
  try {
    await act();
    assert.deepEqual(errors.splice(0), []);
    console.log(`ok   ${name}`);
  } catch (e) {
    failed++;
    console.log(`FAIL ${name}: ${e.message}`);
    await pic(`failed-${failed}`);
  }
}

await check("the home page leads there, and the first visit chooses a PIN", async () => {
  await page.goto(url);
  await page.getByRole("link", { name: "私密對話" }).click();
  await page.getByLabel("選一個 PIN（至少 6 個字）").fill(PIN);
  await page.getByLabel("再打一次").fill("other1");
  await tap("設好並進入");
  await page.getByText("兩次不一樣。").waitFor();
  await page.getByLabel("再打一次").fill(PIN);
  await pic("1-pin");
  await tap("設好並進入");
  await inside();
});
await check("the fingerprint is set up once", async () => {
  await tap("用指紋");
  await page.getByText("設好了，下次用指紋就能進來。").waitFor();
});
await check("words go out and the answer comes", async () => {
  await say("斑馬的秘密");
  await answers(1);
  assert.equal(await page.locator("#talk .me").count(), 1);
  await pic("2-talk");
});
await check("nothing of it is on the phone", async () => {
  const kept = await page.evaluate(async () => {
    const all = [JSON.stringify(localStorage), JSON.stringify(sessionStorage), document.cookie];
    for (const name of await caches.keys()) {
      const c = await caches.open(name);
      for (const r of await c.keys()) all.push(r.url, await (await c.match(r)).text());
    }
    return all.join("\n");
  });
  assert.ok(!kept.includes("斑馬") && !kept.includes("246813"));
});
await check("leaving clears the page, and the fingerprint opens a new conversation", async () => {
  await tap("離開");
  await page.locator("#parts").waitFor();
  assert.ok(!(await page.content()).includes("斑馬"));
  await page.goto(`${url}private`);
  await page.getByRole("button", { name: "用指紋進入" }).waitFor();
  assert.ok(!/false|undefined/.test(await page.locator("body").innerText()));
  await pic("3-door");
  await tap("用指紋進入");
  await inside();
  await page.getByText("新的私密對話").waitFor();
  assert.equal(await page.locator("#talk .me").count(), 0);
});
await check("the earlier one is found and goes on", async () => {
  await tap("以前的");
  await page.locator("#sheet .what").first().waitFor();
  await page.locator("#sheet .what", { hasText: "最後說完" }).waitFor();
  assert.ok(!/false|undefined/.test(await page.locator("body").innerText()));
  await page.waitForTimeout(300);
  await pic("4-past");
  await page.locator("#sheet .what").first().click();
  await page.locator("#talk .me", { hasText: "斑馬" }).waitFor();
  await say("第二句");
  await answers(2);
});
await check("a switch waits for what is on its way and keeps what did not go out", async () => {
  await page.route("**/api/private/send", (r) => r.fulfill({ status: 409, contentType: "application/json", body: '{"why":"refused"}' }));
  await say("沒送出去的話");
  await page.getByText("筆電沒收下這句").waitFor();
  await page.unroute("**/api/private/send");
  await tap("以前的");
  await tap("開新的一段");
  await page.getByText("新的私密對話").waitFor();
  assert.equal(await page.locator("#say").inputValue(), "沒送出去的話");
  await page.locator("#say").fill("");
  await tap("以前的");
  await tap("在這支手機設指紋");
  await tap("不用");
  await tap("以前的");
  await page.locator("#sheet .what").first().click();
  await page.locator("#talk .me", { hasText: "斑馬" }).waitFor();
});
await check("the everyday page does not find it", async () => {
  const other = await context.newPage();
  await other.goto(`${url}#chat`);
  await other.waitForTimeout(1500);
  assert.ok(!(await other.locator("body").innerText()).includes("斑馬"));
  await other.close();
});
await check("an answer can be stopped", async () => {
  await say("STOP-ME 慢慢說");
  await page.locator('#send[data-act="stop"]').click();
  await page.waitForFunction(() => document.querySelector("#send").dataset.act === "send");
});
await check("the page is covered while another app is in front", async () => {
  await page.evaluate(() => {
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  assert.equal(await page.locator("#talk").isVisible(), false);
  await page.evaluate(() => {
    delete document.visibilityState;
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.locator("#talk .me").first().waitFor();
});
await check("it is deleted for good after a second question", async () => {
  await tap("以前的");
  await tap("刪掉現在這段");
  await page.getByText("刪了不能復原").waitFor();
  await pic("5-delete");
  await tap("刪掉");
  await page.getByText("沒有更早的。").waitFor();
  await page.getByRole("button", { name: "關閉" }).click();
  await page.getByText("新的私密對話").waitFor();
});
await check("wrong PINs have to wait", async () => {
  await page.goto(`${url}private`);
  for (let i = 0; i < 6; i++) {
    await page.getByLabel("PIN", { exact: true }).fill("000000");
    await tap("進入");
    await page.getByText(i < 5 ? "不對，再試一次。" : "等 1 分鐘再用 PIN。").waitFor();
    if (i < 5) await page.locator("#gate p[role=alert]").evaluate((p) => (p.textContent = ""));
  }
  await pic("6-wait");
  await tap("用指紋進入"); // still works
  await inside();
});
await check("it closes by itself", async () => {
  await say("還在嗎");
  await answers(1);
  await page.evaluate(() => {
    const real = Date.now;
    Date.now = () => real() + 16 * 60_000;
  });
  await page.getByText("自動離開了").waitFor({ timeout: 10_000 });
  assert.equal(await page.locator("#talk li").count(), 0);
});
await browser.close();
process.exit(failed ? 1 : 0);
