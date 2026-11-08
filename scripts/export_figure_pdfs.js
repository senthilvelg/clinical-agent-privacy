// Export docs/figures/paper/*.svg to vector PDF at ICLR's 5.5 inch text width.
// Optional tooling: needs Node with Playwright and a Chromium it can launch
// (`npm install playwright && npx playwright install chromium`). Fonts load
// from Google Fonts at export time and are embedded in the PDF.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const WIDTH_IN = 5.5;
const dir = process.argv[2] || path.join(__dirname, "..", "docs", "figures", "paper");
const previewScale = Number(process.argv[3] || 0); // >0 also writes PNG previews

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage();
  for (const file of fs.readdirSync(dir).filter((f) => f.endsWith(".svg"))) {
    const svg = fs.readFileSync(path.join(dir, file), "utf8");
    const [, w, h] = svg.match(/viewBox="0 0 (\d+) (\d+)"/).map(Number);
    const heightIn = (WIDTH_IN * h) / w;
    await page.setContent(
      `<html><head><link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700&family=Source+Serif+4:wght@600&display=swap">
       <style>@page{size:${WIDTH_IN}in ${heightIn}in;margin:0}html,body{margin:0}svg{display:block;width:${WIDTH_IN}in;height:${heightIn}in}</style></head>
       <body>${svg}</body></html>`,
      { waitUntil: "networkidle" }
    );
    await page.evaluate(() => document.fonts.ready);
    const out = path.join(dir, file.replace(".svg", ".pdf"));
    await page.pdf({ path: out, width: `${WIDTH_IN}in`, height: `${heightIn}in`, printBackground: true, margin: { top: 0, right: 0, bottom: 0, left: 0 } });
    console.log(`wrote ${out} (${WIDTH_IN} x ${heightIn.toFixed(2)} in)`);
    if (previewScale > 0) {
      await page.setViewportSize({ width: Math.round(WIDTH_IN * 96), height: Math.round(heightIn * 96) });
      await page.screenshot({ path: path.join(dir, file.replace(".svg", "-preview.png")), scale: "css", fullPage: true });
    }
  }
  await browser.close();
})();
