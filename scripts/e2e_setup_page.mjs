// Goes through the setup page in a real browser, with the real installation behind it.
// For a throw-away computer, like e2e_setup.py. Needs Playwright.
//   node scripts/e2e_setup_page.mjs PYTHON ROOT SCREENSHOT_FOLDER
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const [python, root, shots] = process.argv.slice(2);
const ok = (what, yes) => {
  console.log(`${yes ? "ok  " : "FAIL"} ${what}`);
  if (!yes) process.exitCode = 1;
};
const setup = spawn(python, ["-m", "ai_workbench.setup", "--root", root, "wizard", "--no-browser"]);
setup.stderr.pipe(process.stderr);
const url = await new Promise((found) => setup.stdout.once("data", (d) => found(String(d).trim())));
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 900, height: 1000 }, locale: "zh-TW", timezoneId: "Asia/Tokyo" });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && !m.text().includes("422") && errors.push(m.text()));
try {
  await page.goto(url);
  const go = page.getByRole("button", { name: "開始安裝" });
  await go.waitFor();
  ok("the password leaves the address", !page.url().includes("#"));
  ok("the browser's time zone is filled in", (await page.getByLabel("時區").inputValue()) === "Asia/Tokyo");
  await page.screenshot({ path: `${shots}/1-questions.png`, fullPage: true });
  await go.click();
  await page.getByText("至少選一家 AI").waitFor({ timeout: 5000 });
  ok("no AI chosen: said next to the question", true);
  await page.reload();
  await page.getByRole("checkbox", { name: /^Claude/ }).check();
  await go.click();
  await page.getByText("安裝進度").waitFor();
  await page.screenshot({ path: `${shots}/2-progress.png`, fullPage: true });
  await page.getByRole("button", { name: "登入" }).waitFor({ timeout: 240_000 });
  await page.screenshot({ path: `${shots}/3-sign-in.png`, fullPage: true });
  ok("a sign-in is possible before everything is done", true);
  await page.getByRole("heading", { name: "你的 AI 工作台", exact: true }).waitFor({ timeout: 240_000 });
  await page.waitForFunction(() => document.getElementById("progress").hidden, null, { timeout: 240_000 });
  await page.screenshot({ path: `${shots}/4-installed.png`, fullPage: true });
  ok("not signed in: it does not say ready", await page.getByText("可以用了").isHidden());
  await page.setViewportSize({ width: 390, height: 844 });
  const wide = await page.evaluate(() => document.documentElement.scrollWidth > innerWidth);
  ok("nothing sticks out on a narrow window", !wide);
  ok(`no errors on the page ${errors.join("; ")}`, errors.length === 0);
} catch (error) {
  await page.screenshot({ path: `${shots}/failed.png`, fullPage: true });
  ok(String(error), false);
}
await browser.close();
setup.kill("SIGINT");
