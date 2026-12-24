// Is the mark really to be seen? Counted on a screenshot, not asked of the page: the share of the
// window in the mark's yellow, and the box around it.
import { readFileSync } from 'node:fs';
export async function yellow(ctx, png) {
  const p = ctx.__pixels || (ctx.__pixels = await ctx.newPage());
  const data = (Buffer.isBuffer(png) ? png : readFileSync(png)).toString('base64');
  return p.evaluate(async (d) => {
    const b = await createImageBitmap(await (await fetch('data:image/png;base64,' + d)).blob());
    const c = new OffscreenCanvas(b.width, b.height), g = c.getContext('2d', { willReadFrequently: true });
    g.drawImage(b, 0, 0);
    const a = g.getImageData(0, 0, b.width, b.height).data;
    const rows = new Int32Array(b.height), cols = new Int32Array(b.width);
    let n = 0;
    for (let i = 0, k = 0; i < a.length; i += 4, k++) {
      // the three yellows of the beat (SHOW_CSS), exactly: letters have yellowish edges too
      if (a[i] >= 253 && [[210, 63], [219, 102], [230, 148]].some(([g2, b2]) => Math.abs(a[i + 1] - g2) <= 2 && Math.abs(a[i + 2] - b2) <= 3)) { n++; rows[(k / b.width) | 0]++; cols[k % b.width]++; }
    }
    const first = (x) => x.findIndex((v) => v > 3), last = (x) => x.length - 1 - [...x].reverse().findIndex((v) => v > 3);
    return { n, top: first(rows), bottom: last(rows), left: first(cols), right: last(cols), w: b.width, h: b.height };
  }, data);
}
