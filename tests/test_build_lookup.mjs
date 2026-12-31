// 回帰テスト: 「ビルド番号で引く」の修正済み / 未修正の判定 (2026-12-31 追加)
// 実行: node tests/test_build_lookup.mjs   (依存なし・ネットワークなし)
//
// docs/dict/index.html の実物のスクリプトと実物の JSON を読み、入力欄に打ち込んだのと同じ経路で動かす。
// 固定する契約 (判断ログ D-2026-12-31b): 配信日が後というだけで「修正込み」と言わない。
//   メインライン列であること・ビルドID の日付・security patch の 3 つがそろったときだけ修正込みにする。
import { readFileSync } from "node:fs";
import vm from "node:vm";

const root = new URL("..", import.meta.url);
const read = (p) => readFileSync(new URL(p, root), "utf8");
const html = read("docs/dict/index.html");
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]).find((s) => s.includes("function bxClassify"));

const els = {};
const el = (id) => (els[id] ??= { value: "", innerHTML: "", hidden: true, on: {}, addEventListener(t, f) { this.on[t] = f; } });
vm.runInNewContext(script, {
  document: { getElementById: el },
  fetch: async (u) => ({ ok: true, status: 200, json: async () => JSON.parse(read("docs/dict/" + u.replace(/^\.\//, "").split("?")[0])) }),
  console, Promise, Date, setTimeout,
});
await new Promise((r) => setTimeout(r, 100));

function lookup(id) {
  el("bx-input").value = id;
  el("bx-input").on.input();
  const [, fixed, open, unknown] = el("bx-result").innerHTML.split('<div class="bx-group">');
  const ids = (s) => [...s.matchAll(/class="eid">(PXD-\d+)</g)].map((m) => m[1]);
  return { fixed: ids(fixed), open: ids(open), unknown: ids(unknown), openHtml: open };
}

const JULY = ["PXD-0004", "PXD-0038", "PXD-0039", "PXD-0040"]; // fixed_in = CP2A.260705.006
let pass = 0, fail = 0;
const check = (name, ok, detail = "") => { ok ? pass++ : fail++; console.log(`[${ok ? "PASS" : "FAIL"}] ${name}${ok ? "" : "  -> " + detail}`); };
const none = (r) => !JULY.some((x) => r.fixed.includes(x));
const all = (r) => JULY.every((x) => r.fixed.includes(x));

let r = lookup("CD1A.260618.001.A7");
check("8月配信・中身は6月 (Pixel 11 発売時) は、7月の修正込みにしない", none(r), r.fixed.join());
check("  その理由を画面に出す", /配信は後/.test(r.openHtml), r.openHtml.slice(0, 300));
r = lookup("CD1A.261005.003");
check("新機種の専用列は、日付が後でも修正込みと断定しない", none(r), r.fixed.join());
check("CP2A.260605.012 (修正より前) は未修正", none(lookup("CP2A.260605.012")));
r = lookup("CP2A.260705.006"); check("修正ビルドそのものは修正済み", all(r), r.fixed.join());
r = lookup("CP2A.260805.005"); check("次の月のメインラインは修正済み", all(r), r.fixed.join());
r = lookup("CP3A.261005.002.A2"); check("12月配信・中身は10月でも、7月の修正は入っている", all(r), r.fixed.join());
r = lookup("cp4a.261205.008.b2"); check("最新 (小文字入力でも) は修正済み", all(r), r.fixed.join());

check("ウィジェット消失 (PXD-0043) は 9月 QPR1 で修正済み", lookup("CP3A.260905.009").fixed.includes("PXD-0043"));
check("  8月の版ではまだ未修正", lookup("CP2A.260805.005").open.includes("PXD-0043"));

const total = JSON.parse(read("docs/dict/data/entries.json")).length;
const builds = JSON.parse(read("docs/dict/data/builds.json")).builds;
const bad = builds.filter((b) => { const x = lookup(b.build_id); return x.fixed.length + x.open.length + x.unknown.length !== total; });
check(`全 ${builds.length} ビルドで ①+②+③ = 全 ${total} 件`, bad.length === 0, bad.map((b) => b.build_id).join());
r = lookup("ZZ9A.999999.999"); check("未収載の ID では 1 件も修正済みにしない", r.fixed.length === 0, r.fixed.join());

console.log(`---\n${pass}/${pass + fail} passed`);
process.exit(fail ? 1 : 0);
