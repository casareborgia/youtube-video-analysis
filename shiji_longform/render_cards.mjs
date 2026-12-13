import fs from "node:fs";
import os from "node:os";
import path from "node:path";

// puppeteer-core 는 connect-ai-slides-web 설치본의 것을 쓴다. 판(0.6.0, 0.7.0 …)이 바뀌어도 찾도록 가장 높은 판을 고른다.
// 다른 곳에 있으면 PUPPETEER_CORE 에 puppeteer-core.js 경로를 준다.
function findPuppeteer() {
  if (process.env.PUPPETEER_CORE) return process.env.PUPPETEER_CORE;
  const root = path.join(os.homedir(), ".connect-ai", "connect-ai-slides-web");
  const rel = "node_modules/puppeteer-core/lib/esm/puppeteer/puppeteer-core.js";
  const versions = fs.existsSync(root) ? fs.readdirSync(root) : [];
  versions.sort((a, b) => b.localeCompare(a, undefined, { numeric: true }));
  for (const v of versions) {
    const p = path.join(root, v, rel);
    if (fs.existsSync(p)) return p;
  }
  throw new Error(`puppeteer-core 를 찾지 못했습니다: ${root}/<판>/${rel} (PUPPETEER_CORE 로 경로를 줄 수 있습니다)`);
}
const puppeteer = (await import(findPuppeteer())).default;

const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

// 카드 내용은 편마다 episode.json 의 cards 에 있다. longform.py cards <ep_dir> 가 out 을 절대 경로로 바꾼 목록 파일을 넘긴다.
const cardsFile = process.argv[2];
if (!cardsFile) {
  console.error("사용법: node render_cards.mjs <cards.json>  (보통 python shiji_longform/longform.py cards <편 폴더>)");
  process.exit(2);
}
const CARDS = JSON.parse(fs.readFileSync(cardsFile, "utf8"));

function buildHtml(c) {
  return `<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8" />
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    width: 1920px; height: 1080px;
    background: radial-gradient(ellipse at 50% 42%, #1d1710 0%, #0d0b09 58%, #070605 100%);
    color: #f3ece0;
    font-family: "Apple SD Gothic Neo", "Noto Sans KR", -apple-system, sans-serif;
    display: flex; flex-direction: column; justify-content: space-between;
    padding: 88px 128px;
    position: relative; overflow: hidden;
  }
  .border-frame {
    position: absolute; inset: 36px;
    border: 1px solid rgba(214, 168, 92, 0.22);
    pointer-events: none;
  }
  .kicker {
    font-size: 22px; letter-spacing: 0.24em; color: #d6a85c;
    font-weight: 600; text-transform: uppercase;
  }
  .center {
    display: flex; flex-direction: column; align-items: center; text-align: center;
    gap: 32px; max-width: 1460px; margin: 0 auto;
  }
  .hanja {
    font-family: "AppleMyungjo", "NanumMyeongjo", Georgia, serif;
    font-size: 74px; letter-spacing: 0.18em; color: rgba(214, 168, 92, 0.92);
    font-weight: 400;
  }
  .divider {
    width: 96px; height: 2px;
    background: linear-gradient(90deg, transparent, #d6a85c, transparent);
  }
  .title {
    font-size: 54px; line-height: 1.42; font-weight: 700;
    color: #fbf7ef; white-space: pre-line; word-break: keep-all;
  }
  .sub {
    font-size: 26px; line-height: 1.65; color: rgba(243, 236, 224, 0.72);
    white-space: pre-line; word-break: keep-all; max-width: 1180px;
  }
  .foot {
    display: flex; justify-content: space-between; align-items: center;
    font-size: 20px; letter-spacing: 0.16em; color: rgba(214, 168, 92, 0.75);
  }
</style>
</head>
<body>
  <div class="border-frame"></div>
  <div class="kicker">${c.kicker}</div>
  <div class="center">
    <div class="hanja">${c.hanja}</div>
    <div class="divider"></div>
    <div class="title">${c.title}</div>
    <div class="sub">${c.sub}</div>
  </div>
  <div class="foot">
    <span>${c.foot}</span>
    <span>@SHIJIFILES</span>
  </div>
</body>
</html>`;
}

const browser = await puppeteer.launch({
  executablePath: CHROME,
  headless: true,
  args: ["--no-sandbox", "--disable-setuid-sandbox"],
});

try {
  const page = await browser.newPage();
  await page.setViewport({ width: 1920, height: 1080, deviceScaleFactor: 1 });
  for (const c of CARDS) {
    fs.mkdirSync(path.dirname(c.out), { recursive: true });
    await page.setContent(buildHtml(c), { waitUntil: "load" });
    await page.screenshot({ path: c.out, type: "png" });
    console.log("Rendered:", c.out);
  }
} finally {
  await browser.close();
}
