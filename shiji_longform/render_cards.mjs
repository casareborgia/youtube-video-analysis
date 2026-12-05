import puppeteer from "/Users/leeseungjun/.connect-ai/connect-ai-slides-web/0.7.0/node_modules/puppeteer-core/lib/esm/puppeteer/puppeteer-core.js";
import fs from "node:fs";
import path from "node:path";

const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const CARDS = [
  {
    out: "/Users/leeseungjun/coding/모션그래픽실습/shiji-longform/ep01-hanshin/scenes/05_outro.png",
    kicker: "SHIJI FILES · EP.01 EPILOGUE",
    hanja: "淮陰侯列傳",
    title: "“한신이 겸손을 배웠다면,\n그의 공적은 주공과 태공에 버금갔을 것이다.”",
    sub: "— 사마천 《사기(史記)》 권92 회음후열전",
    foot: "NEXT EPISODE · 진(秦) 제국을 무너뜨린 4명의 남자",
  },
  {
    out: "/Users/leeseungjun/coding/모션그래픽실습/shiji-longform/ep02-qin-fall/scenes/01_shangyang.png",
    kicker: "CHAPTER 01 · 상앙(商鞅) · BC 356 — BC 338",
    hanja: "作法自斃",
    title: "“내가 만든 법이\n나를 이렇게 가두는구나.”",
    sub: "귀족도 예외 없는 냉혹한 변법으로 진나라를 최강국으로 만들었지만,\n결국 자신이 세운 법에 쫓겨 국경 여관에서 최후를 맞은 설계자",
    foot: "SHIJI FILES · 사기 상군열전(商君列傳)",
  },
  {
    out: "/Users/leeseungjun/coding/모션그래픽실습/shiji-longform/ep02-qin-fall/scenes/02_lubuwei.png",
    kicker: "CHAPTER 02 · 여불위(呂不韋) · BC 250 — BC 235",
    hanja: "奇貨可居",
    title: "“나라의 왕을 세우면\n이익이 몇 배입니까?”",
    sub: "조나라 인질 왕자 자초에게 전 재산을 투자해 진시황의 시대를 열었지만,\n권력의 정점에서 스스로 생을 마감한 제국의 상인 승상",
    foot: "SHIJI FILES · 사기 여불위열전(呂不韋列傳)",
  },
  {
    out: "/Users/leeseungjun/coding/모션그래픽실습/shiji-longform/ep02-qin-fall/scenes/04_chensheng.png",
    kicker: "CHAPTER 04 · 진승(陳勝) · BC 209 대택향 봉기",
    hanja: "王侯將相 寧有種乎",
    title: "“왕후장상의 씨가\n따로 있단 말인가!”",
    sub: "폭우에 발이 묶인 900명의 농부가 들어 올린 대나무 창 하나가\n천 년을 꿈꾸던 진 제국을 15년 만에 무너뜨렸다",
    foot: "SHIJI FILES · 사기 진섭세가(陳涉世家)",
  },
  {
    out: "/Users/leeseungjun/coding/모션그래픽실습/shiji-longform/ep02-qin-fall/scenes/05_outro.png",
    kicker: "SHIJI FILES · EP.02 EPILOGUE",
    hanja: "史記 · 秦帝國",
    title: "법으로 세운 제국은 법의 가혹함에 무너졌고,\n거짓을 진실이라 부른 순간 백성의 마음을 잃었다.",
    sub: "2천 년 전 사마천의 기록은 지금도 같은 질문을 던집니다",
    foot: "NEXT EPISODE · 강을 등진 미친 장군 — 한신(韓信)",
  },
];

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
