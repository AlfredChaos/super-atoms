/**
 * Mock World Canvas + assets + version files/diff endpoints (docs/api/05, 06).
 * Stand-in for browser evidence and local frontend development only:
 * - AIGC jobs use a mock provider with timed SSE transitions (fail when the
 *   prompt contains "fail"/"失败"; retry succeeds).
 * - Media bytes are tiny generated PNG stand-ins; preview/published URLs stay
 *   path-based stand-ins for the real pv-* / <slug> subdomains.
 * Real behavior lives in app/api/canvas.py, app/api/assets.py, app/api/versions.py.
 */
import { Buffer } from "node:buffer";
import crypto from "node:crypto";
import zlib from "node:zlib";

const ASSET_MAX_BYTES = 25 * 1024 * 1024;
const ALLOWED_MIMES = new Set([
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/gif",
  "video/mp4",
  "video/webm",
  "audio/mpeg",
  "audio/wav",
  "text/plain",
  "text/markdown",
]);
const MIME_BY_EXT = {
  png: "image/png",
  jpg: "image/jpeg",
  jpeg: "image/jpeg",
  webp: "image/webp",
  gif: "image/gif",
  mp4: "video/mp4",
  webm: "video/webm",
  mp3: "audio/mpeg",
  wav: "audio/wav",
  txt: "text/plain",
  md: "text/markdown",
};
const REJECTED_EXT = new Set(["svg", "html", "htm", "js", "mjs", "cjs", "jsx", "ts", "tsx"]);
const LANGUAGE_BY_EXT = {
  tsx: "tsx", ts: "ts", jsx: "jsx", js: "js", mjs: "js", cjs: "js",
  json: "json", css: "css", scss: "scss", html: "html", htm: "html",
  md: "md", mdx: "md", py: "py", sh: "sh", bash: "sh", yaml: "yaml",
  yml: "yml", toml: "toml", sql: "sql",
};

const sha256Hex = (value) => crypto.createHash("sha256").update(value).digest("hex");

/* ------------------------------------------------------------------ */
/* State bootstrap                                                     */
/* ------------------------------------------------------------------ */

export function initWorkspaceState(state, projectId) {
  state.canvasItems.set(projectId, []);
  state.canvasGroups.set(projectId, []);
  state.canvasViewport.set(projectId, { x: 0, y: 0, zoom: 1 });
  state.canvasRevision.set(projectId, 0);
}

/* ------------------------------------------------------------------ */
/* Generated PNG stand-ins                                             */
/* ------------------------------------------------------------------ */

let crcTable = null;
function crc32(buffer) {
  if (!crcTable) {
    crcTable = new Uint32Array(256);
    for (let n = 0; n < 256; n += 1) {
      let c = n;
      for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      crcTable[n] = c >>> 0;
    }
  }
  let c = 0xffffffff;
  for (const byte of buffer) c = crcTable[(c ^ byte) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function pngChunk(type, data) {
  const length = Buffer.alloc(4);
  length.writeUInt32BE(data.length, 0);
  const typeAndData = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const crc = Buffer.alloc(4);
  crc.writeUInt32BE(crc32(typeAndData), 0);
  return Buffer.concat([length, typeAndData, crc]);
}

function makePng(width, height, topColor, bottomColor) {
  const stride = width * 3 + 1;
  const raw = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y += 1) {
    const t = height > 1 ? y / (height - 1) : 0;
    const row = y * stride;
    raw[row] = 0;
    for (let x = 0; x < width; x += 1) {
      const offset = row + 1 + x * 3;
      for (let channel = 0; channel < 3; channel += 1) {
        raw[offset + channel] = Math.round(
          topColor[channel] + (bottomColor[channel] - topColor[channel]) * t,
        );
      }
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8;
  header[9] = 2;
  return Buffer.concat([
    Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
    pngChunk("IHDR", header),
    pngChunk("IDAT", zlib.deflateSync(raw)),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
}

/* ------------------------------------------------------------------ */
/* Version file templates (24 files, one moderately long App.tsx)      */
/* ------------------------------------------------------------------ */

function appSource(versionNumber, hasBooking) {
  const lines = [
    `// 山野咖啡官网 App · 版本 V${versionNumber}`,
    'import { useMemo, useState } from "react";',
    'import { Header } from "./components/Header";',
    'import { Hero } from "./components/Hero";',
    'import { MenuSection } from "./components/MenuSection";',
    'import { AboutSection } from "./components/AboutSection";',
    'import { VisitSection } from "./components/VisitSection";',
    'import { Footer } from "./components/Footer";',
  ];
  if (hasBooking) lines.push('import { BookingForm } from "./components/BookingForm";');
  lines.push(
    'import { MENU_ITEMS } from "./data/menu";',
    'import { OPENING_HOURS } from "./data/hours";',
    'import { TESTIMONIALS } from "./data/testimonials";',
    "",
    'const NAV_ITEMS = ["首页", "菜单", "关于", "到店"];',
    "",
    "export function App() {",
    '  const [activeSection, setActiveSection] = useState("home");',
    "  const [highlightedCategory, setHighlightedCategory] = useState(\"all\");",
    "  const featuredItems = useMemo(",
    '    () => MENU_ITEMS.filter((item) => item.featured),',
    "    [],",
    "  );",
    "  const visibleItems = useMemo(",
    '    () => (highlightedCategory === "all"',
    "      ? MENU_ITEMS",
    "      : MENU_ITEMS.filter((item) => item.category === highlightedCategory)),",
    "    [highlightedCategory],",
    "  );",
    "",
    "  function handleNavigate(label) {",
    '    const next = label === "首页" ? "home" : label === "菜单" ? "menu" : label === "关于" ? "about" : "visit";',
    "    setActiveSection(next);",
    "    const target = document.getElementById(next);",
    '    if (target && typeof target.scrollIntoView === "function") {',
    "      target.scrollIntoView({ behavior: \"smooth\" });",
    "    }",
    "  }",
    "",
    "  return (",
    '    <div className="app-shell">',
    "      <Header items={NAV_ITEMS} onNavigate={handleNavigate} />",
    "      <main>",
    '        <Hero section={activeSection} />',
    "        <MenuSection",
    "          items={visibleItems}",
    "          featured={featuredItems}",
    "          activeCategory={highlightedCategory}",
    "          onCategoryChange={setHighlightedCategory}",
    "        />",
    "        <AboutSection />",
    "        <VisitSection hours={OPENING_HOURS} testimonials={TESTIMONIALS} />",
    "        {!IS_BOOKING_ENABLED ? null : <BookingForm />}",
    "      </main>",
    "      <Footer />",
    "    </div>",
    "  );",
    "}",
    "",
    "const IS_BOOKING_ENABLED = " + (hasBooking ? "true" : "false") + ";",
    "",
    "export default App;",
  );
  return lines.join("\n") + "\n";
}

function stylesSource(hasBooking) {
  const lines = [
    ":root {",
    "  --ink: #2a2320;",
    "  --paper: #faf6f1;",
    "  --apricot: #b04619;",
    "  --clay: #eee9e3;",
    "  --sage: #2a6e52;",
    "}",
    "body { margin: 0; font-family: Geist, system-ui, sans-serif; background: var(--paper); color: var(--ink); }",
    ".app-shell { min-height: 100vh; display: flex; flex-direction: column; }",
    ".site-header { position: sticky; top: 0; background: rgba(250, 246, 241, 0.92); backdrop-filter: blur(8px); }",
    ".hero { padding: 72px 24px; background: linear-gradient(160deg, #f3e7dc, #faf6f1); }",
    ".section { padding: 48px 24px; max-width: 1080px; margin: 0 auto; }",
    ".menu-grid { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); }",
    ".menu-card { border: 1px solid var(--clay); border-radius: 16px; padding: 16px; background: #fff; }",
    ".visit-grid { display: grid; gap: 24px; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); }",
    "@media (max-width: 640px) { .hero { padding: 48px 16px; } .section { padding: 32px 16px; } }",
  ];
  if (hasBooking) {
    lines.push(
      ".booking-form { display: grid; gap: 12px; max-width: 520px; padding: 20px; border: 1px solid var(--clay); border-radius: 20px; background: #fff; }",
      ".booking-form input, .booking-form select { height: 40px; border: 1px solid #ded4c8; border-radius: 10px; padding: 0 12px; }",
      ".booking-form button { height: 42px; border: 0; border-radius: 10px; background: var(--apricot); color: #fff; font-weight: 600; }",
    );
  }
  return lines.join("\n") + "\n";
}

function menuSource(hasBooking) {
  const lines = [
    "export const MENU_ITEMS = [",
    '  { id: "pour-over", name: "手冲单品", category: "coffee", price: 38, featured: true, note: "当日豆单" },',
    '  { id: "latte", name: "山野拿铁", category: "coffee", price: 32, featured: true, note: "燕麦奶可选" },',
    '  { id: "cold-brew", name: "冷萃咖啡", category: "coffee", price: 34, featured: false, note: "12 小时低温萃取" },',
    '  { id: "matcha", name: "宇治抹茶", category: "tea", price: 36, featured: false, note: "微苦回甘" },',
    '  { id: "plum", name: "青梅气泡", category: "tea", price: 28, featured: true, note: "季节限定" },',
    '  { id: "cheesecake", name: "巴斯克蛋糕", category: "dessert", price: 42, featured: false, note: "每日限量" },',
  ];
  if (hasBooking) {
    lines.push(
      '  { id: "set-brunch", name: "周末早午餐套餐", category: "brunch", price: 68, featured: true, note: "仅周末供应" },',
    );
  }
  lines.push("];", "", "export const CATEGORIES = [", '  { id: "all", label: "全部" },', '  { id: "coffee", label: "咖啡" },', '  { id: "tea", label: "茶饮" },', '  { id: "dessert", label: "甜点" },');
  if (hasBooking) lines.push('  { id: "brunch", label: "早午餐" },');
  lines.push("];", "");
  return lines.join("\n");
}

function bookingFormSource() {
  return [
    '// 到店预约表单（V2 新增）',
    'import { useState } from "react";',
    "",
    "export function BookingForm() {",
    '  const [name, setName] = useState("");',
    '  const [phone, setPhone] = useState("");',
    "  const [time, setTime] = useState(\"\");",
    "  const [message, setMessage] = useState(\"\");",
    "  const [submitting, setSubmitting] = useState(false);",
    "",
    "  async function submit(event) {",
    "    event.preventDefault();",
    "    if (!name.trim() || !phone.trim() || !time.trim()) {",
    '      setMessage("请填写姓名、手机号和到店时间。");',
    "      return;",
    "    }",
    "    setSubmitting(true);",
    "    try {",
    '      if (window.atomsdb && typeof window.atomsdb.set === "function") {',
    '        await window.atomsdb.set("booking:last", { name, phone, time, createdAt: new Date().toISOString() });',
    "      }",
    '      setMessage("已收到，我们会在 24 小时内回电。");',
    "    } catch (error) {",
    '      setMessage("提交失败，请稍后重试。");',
    "    } finally {",
    "      setSubmitting(false);",
    "    }",
    "  }",
    "",
    "  return (",
    '    <section id="booking" className="section">',
    '      <h2>到店预约</h2>',
    '      <form className="booking-form" onSubmit={submit}>',
    '        <input aria-label="姓名" placeholder="姓名" value={name} onChange={(event) => setName(event.target.value)} />',
    '        <input aria-label="手机号" placeholder="手机号" value={phone} onChange={(event) => setPhone(event.target.value)} />',
    '        <input aria-label="到店时间" type="datetime-local" value={time} onChange={(event) => setTime(event.target.value)} />',
    '        <button type="submit" disabled={submitting}>{submitting ? "提交中…" : "提交预约"}</button>',
    "        {message ? <p role=\"status\">{message}</p> : null}",
    "      </form>",
    "    </section>",
    "  );",
    "}",
    "",
  ].join("\n");
}

function menuSectionSource(hasBooking) {
  const lines = [
    "export function MenuSection({ items, featured, activeCategory, onCategoryChange }) {",
    "  return (",
    '    <section id="menu" className="section">',
    "      <h2>菜单</h2>",
    '      <div className="menu-grid">',
    "        {items.map((item) => (",
    '          <article key={item.id} className="menu-card">',
    "            <strong>{item.name}</strong>",
    "            <span>¥{item.price}</span>",
    "            <p>{item.note}</p>",
    "            {item.featured ? <em>推荐</em> : null}",
    "          </article>",
    "        ))}",
    "      </div>",
    "      <p>精选 {featured.length} 项 · 当前分类 {activeCategory}</p>",
    "    </section>",
    "  );",
    "}",
    "",
  ];
  if (hasBooking) lines.push("// V2: 新增周末早午餐分类");
  return lines.join("\n");
}

function versionFilesFor(versionNumber) {
  const n = Math.max(1, Number(versionNumber) || 1);
  const hasBooking = n >= 2;
  const files = {};
  files["index.html"] = [
    "<!doctype html>",
    '<html lang="zh-CN">',
    "  <head>",
    '    <meta charset="UTF-8" />',
    '    <meta name="viewport" content="width=device-width, initial-scale=1.0" />',
    `    <title>山野咖啡 · V${n}</title>`,
    "  </head>",
    "  <body>",
    '    <div id="root"></div>',
    '    <script type="module" src="/src/main.tsx"></script>',
    "  </body>",
    "</html>",
    "",
  ].join("\n");
  files["src/main.tsx"] = [
    'import { StrictMode } from "react";',
    'import { createRoot } from "react-dom/client";',
    'import { App } from "./App";',
    'import "./styles.css";',
    "",
    'createRoot(document.getElementById("root")).render(',
    "  <StrictMode>",
    "    <App />",
    "  </StrictMode>,",
    ");",
    "",
  ].join("\n");
  files["src/App.tsx"] = appSource(n, hasBooking);
  files["src/styles.css"] = stylesSource(hasBooking);
  files["src/data/menu.ts"] = menuSource(hasBooking);
  files["src/data/hours.ts"] = [
    "export const OPENING_HOURS = [",
    '  { day: "周一至周五", time: "08:00 – 20:00" },',
    '  { day: "周六至周日", time: "09:00 – 21:30" },',
    "];",
    "",
  ].join("\n");
  files["src/data/testimonials.ts"] = [
    "export const TESTIMONIALS = [",
    '  { name: "林小姐", text: "手冲很干净，窗边的位置很舒服。" },',
    '  { name: "陈先生", text: "周末早午餐的分量很足。" },',
    "];",
    "",
  ].join("\n");
  files["src/components/Header.tsx"] = [
    "export function Header({ items, onNavigate }) {",
    "  return (",
    '    <header className="site-header">',
    "      <strong>山野咖啡</strong>",
    "      <nav>",
    "        {items.map((label) => (",
    '          <button key={label} type="button" onClick={() => onNavigate(label)}>{label}</button>',
    "        ))}",
    "      </nav>",
    "    </header>",
    "  );",
    "}",
    "",
  ].join("\n");
  files["src/components/Hero.tsx"] = [
    "export function Hero({ section }) {",
    "  return (",
    '    <section className="hero">',
    "      <p>山野之间，一杯好咖啡</p>",
    "      <h1>把周末留给山野与手冲</h1>",
    "      <p>当前区块：{section}</p>",
    "    </section>",
    "  );",
    "}",
    "",
  ].join("\n");
  files["src/components/MenuSection.tsx"] = menuSectionSource(hasBooking);
  files["src/components/AboutSection.tsx"] = [
    "export function AboutSection() {",
    "  return (",
    '    <section id="about" className="section">',
    "      <h2>关于我们</h2>",
    "      <p>我们只选当季生豆，小批量烘焙，手冲出品。</p>",
    "    </section>",
    "  );",
    "}",
    "",
  ].join("\n");
  files["src/components/VisitSection.tsx"] = [
    "export function VisitSection({ hours, testimonials }) {",
    "  return (",
    '    <section id="visit" className="section visit-grid">',
    "      <div>",
    "        <h2>到店信息</h2>",
    "        <ul>{hours.map((entry) => <li key={entry.day}>{entry.day}：{entry.time}</li>)}</ul>",
    "      </div>",
    "      <div>",
    "        <h2>客人说</h2>",
    "        <ul>{testimonials.map((entry) => <li key={entry.name}>{entry.name}：{entry.text}</li>)}</ul>",
    "      </div>",
    "    </section>",
    "  );",
    "}",
    "",
  ].join("\n");
  files["src/components/Footer.tsx"] = [
    "export function Footer() {",
    "  return (",
    '    <footer className="section">',
    "      <p>山野咖啡 · 营业时间以门店公告为准</p>",
    "    </footer>",
    "  );",
    "}",
    "",
  ].join("\n");
  files["src/content/story.md"] = [
    "# 山野咖啡的故事",
    "",
    "我们在城市边缘开了一间小店，只做当季豆单与简单的甜点。",
    "",
    "- 手冲豆单每周更新",
    "- 甜点每日限量",
    "- 周末提供早午餐",
    "",
  ].join("\n");
  files["README.md"] = [
    "# 山野咖啡 · 品牌官网",
    "",
    "Vite + React 构建的菜单展示与到店预约页面。",
    "",
    "## 脚本",
    "",
    "- `pnpm dev` 本地预览",
    "- `pnpm build` 构建产物",
    "",
  ].join("\n");
  for (let index = 1; index <= 8; index += 1) {
    const id = String(index).padStart(2, "0");
    files[`src/content/notes-${id}.md`] = [
      `# 内容草稿 ${id}`,
      "",
      `这是第 ${id} 篇店面与豆单记录，供页面文案摘录使用。`,
      "",
      `- 版本：V${n}`,
      "- 状态：草稿",
      "",
    ].join("\n");
  }
  if (hasBooking) files["src/components/BookingForm.tsx"] = bookingFormSource();
  return files;
}

function computeFileStats(files) {
  let fileCount = 0;
  let totalBytes = 0;
  for (const content of Object.values(files)) {
    const bytes = Buffer.byteLength(content, "utf8");
    fileCount += 1;
    totalBytes += bytes;
  }
  return { file_count: fileCount, total_bytes: totalBytes };
}

export function registerVersionFiles(state, version) {
  const files = versionFilesFor(version.number);
  state.versionFiles.set(version.id, files);
  const stats = computeFileStats(files);
  version.file_count = stats.file_count;
  version.total_bytes = stats.total_bytes;
  return version;
}

function languageForPath(path) {
  const filename = path.split("/").pop() ?? path;
  const dot = filename.lastIndexOf(".");
  if (dot <= 0) return "text";
  return LANGUAGE_BY_EXT[filename.slice(dot + 1).toLowerCase()] ?? "text";
}

/* ------------------------------------------------------------------ */
/* Seed demo workspace (MOCK_SEED_DEMO=1)                              */
/* ------------------------------------------------------------------ */

export function seedWorkspaceDemo({
  state,
  createConversation,
  emit,
  now,
  uid,
  previewOrigin,
}) {
  const projectId = "p_demo";
  const project = state.projects.get(projectId);
  if (!project) return;
  if ((state.versions.get(projectId) ?? []).length > 0) return;

  const filesV1 = versionFilesFor(1);
  const filesV2 = versionFilesFor(2);
  const v1Stats = computeFileStats(filesV1);
  const v2Stats = computeFileStats(filesV2);
  const previewSlug1 = "pv-demo0001a2b3c";
  const previewSlug2 = "pv-demo0002d4e5f";
  const previewUrl = (slug) => `${previewOrigin}/preview/${slug}/`;

  const v1 = {
    id: "v_demo_1",
    project_id: projectId,
    number: 1,
    status: "verified",
    branch: "main",
    parent_version_id: null,
    restored_from_version_id: null,
    source_type: "chat",
    source_id: null,
    ticket_id: "t_demo_1",
    summary: "初始化山野咖啡官网与菜单展示",
    entry_file: "index.html",
    pages: [{ path: "/", title: "首页" }],
    eval_score: "4/4",
    preview_slug: previewSlug1,
    preview_url: previewUrl(previewSlug1),
    preview_enabled: true,
    created_at: now(),
    verified_at: now(),
    file_count: v1Stats.file_count,
    total_bytes: v1Stats.total_bytes,
    build: { id: uid("b"), status: "passed", duration_ms: 14200, error: null },
    eval_detail: {
      verdict: "pass",
      hard_checks: { console_errors: 0, page_errors: 0, failed_requests: 0 },
      checks: [
        { item: "首页可访问且无 console error", result: "pass", evidence: "GET / 200；console_errors=0" },
        { item: "菜单列表展示", result: "pass", evidence: "6 个菜单项渲染正常" },
        { item: "移动端布局", result: "pass", evidence: "390×844 无横向滚动" },
        { item: "页面标题", result: "pass", evidence: "title 包含山野咖啡" },
      ],
    },
  };
  const v2 = {
    ...v1,
    id: "v_demo_2",
    number: 2,
    parent_version_id: v1.id,
    ticket_id: "t_demo_2",
    summary: "新增到店预约表单与周末早午餐分类",
    pages: [
      { path: "/", title: "首页" },
      { path: "/menu", title: "菜单" },
    ],
    eval_score: "5/5",
    preview_slug: previewSlug2,
    preview_url: previewUrl(previewSlug2),
    created_at: now(),
    verified_at: now(),
    file_count: v2Stats.file_count,
    total_bytes: v2Stats.total_bytes,
    build: { id: uid("b"), status: "passed", duration_ms: 18400, error: null },
    eval_detail: {
      verdict: "pass",
      hard_checks: { console_errors: 0, page_errors: 0, failed_requests: 0 },
      checks: [
        { item: "首页可访问且无 console error", result: "pass", evidence: "GET / 200；console_errors=0" },
        { item: "预约表单校验与提交反馈", result: "pass", evidence: "空字段提示错误；提交后显示已收到" },
        { item: "atomsdb 持久化写入", result: "pass", evidence: "提交后写入 booking:last，刷新仍在" },
        { item: "移动端布局", result: "pass", evidence: "390×844 无横向滚动" },
        { item: "菜单页面路由", result: "pass", evidence: "/menu 返回 200" },
      ],
    },
  };
  state.versionFiles.set(v1.id, filesV1);
  state.versionFiles.set(v2.id, filesV2);
  state.versions.set(projectId, [v1, v2]);
  project.head_version_id = v2.id;
  project.updated_at = now();

  // Material group + a ready uploaded image asset referenced by V2.
  const heroPng = makePng(320, 200, [176, 70, 25], [250, 246, 241]);
  const group = {
    id: "cg_demo_material",
    project_id: projectId,
    label: "素材",
    x: 40,
    y: 280,
    width: 620,
    height: 300,
    z_index: 0,
    created_at: now(),
    updated_at: now(),
  };
  state.canvasGroups.set(projectId, [group]);
  const asset = {
    id: "as_demo_hero",
    project_id: projectId,
    kind: "image",
    source: "upload",
    status: "ready",
    original_filename: "hero.png",
    mime: "image/png",
    bytes: heroPng.length,
    sha256: sha256Hex(heroPng),
    width: 320,
    height: 200,
    duration_ms: null,
    meta: {
      purpose: "canvas",
      place_on_canvas: true,
      group_id: group.id,
      prompt: null,
      provider: null,
      model: null,
    },
    created_by: "owner",
    created_by_agent_id: null,
    ticket_id: null,
    run_id: null,
    referenced_by_versions: [
      { id: v2.id, number: 2, path: "public/assets/hero.png", sha256: sha256Hex(heroPng) },
    ],
    archived_at: null,
    created_at: now(),
    updated_at: now(),
  };
  state.assets.set(asset.id, asset);
  state.assetContent.set(asset.id, { data: heroPng, mime: "image/png", thumbnail: heroPng });
  state.assetJobs.set(asset.id, {
    id: "aj_demo_hero",
    project_id: projectId,
    asset_id: asset.id,
    type: "upload_process",
    provider_config_id: null,
    prompt: null,
    params: {},
    status: "succeeded",
    error: null,
    attempts: 1,
    started_at: now(),
    finished_at: now(),
    created_at: now(),
  });
  const node = {
    id: "cn_demo_asset",
    project_id: projectId,
    item_type: "asset",
    ref_id: asset.id,
    x: 60,
    y: 316,
    width: 180,
    height: 110,
    z_index: 2,
    group_id: group.id,
    data: {},
    created_at: now(),
    updated_at: now(),
  };
  state.canvasItems.set(projectId, [node]);

  const conversation = createConversation(projectId, "主聊天");
  const card = {
    id: "card_demo_preview",
    project_id: projectId,
    conversation_id: conversation.id,
    ticket_id: "t_demo_2",
    request_id: null,
    kind: "preview",
    state: "pending",
    payload: {
      version_id: v2.id,
      preview_url: v2.preview_url,
      summary: v2.summary,
      eval_score: v2.eval_score,
    },
    created_at: now(),
    completed_at: null,
  };
  state.cards.get(conversation.id).push(card);
  emit(projectId, "card.created", { card }, { conversation_id: conversation.id, ticket_id: card.ticket_id });
}

/* ------------------------------------------------------------------ */
/* Helpers shared by routes                                            */
/* ------------------------------------------------------------------ */

function sortByCreated(a, b) {
  return (a.created_at ?? "").localeCompare(b.created_at ?? "") || a.id.localeCompare(b.id);
}

function nodeView(node) {
  return { ...node, data: node.data ?? {} };
}

function groupView(group) {
  return { ...group };
}

function assetCanvasNodeId(state, assetId) {
  for (const items of state.canvasItems.values()) {
    const node = items.find((item) => item.item_type === "asset" && item.ref_id === assetId);
    if (node) return node.id;
  }
  return null;
}

function assetView(state, asset) {
  const job = state.assetJobs.get(asset.id);
  const thumbnailAvailable =
    (asset.kind === "image" || asset.kind === "video") &&
    ["pending", "processing", "ready", "archived"].includes(asset.status);
  return {
    id: asset.id,
    project_id: asset.project_id,
    kind: asset.kind,
    source: asset.source,
    status: asset.status,
    original_filename: asset.original_filename ?? null,
    mime: asset.mime ?? null,
    bytes: asset.bytes ?? 0,
    sha256: asset.sha256 ?? null,
    width: asset.width ?? null,
    height: asset.height ?? null,
    duration_ms: asset.duration_ms ?? null,
    meta: asset.meta ?? {},
    created_by: asset.created_by ?? "owner",
    created_by_agent_id: asset.created_by_agent_id ?? null,
    ticket_id: asset.ticket_id ?? null,
    run_id: asset.run_id ?? null,
    latest_job_id: job?.id ?? null,
    canvas_node_id: assetCanvasNodeId(state, asset.id),
    referenced_by_versions: asset.referenced_by_versions ?? [],
    content_url: `/api/assets/${asset.id}/content`,
    thumbnail_url: thumbnailAvailable ? `/api/assets/${asset.id}/thumbnail` : null,
    archived_at: asset.archived_at ?? null,
    created_at: asset.created_at,
    updated_at: asset.updated_at,
  };
}

function jobView(job) {
  return { ...job };
}

function lineDiff(path, oldText, newText) {
  const a = oldText ? oldText.split("\n") : [];
  const b = newText ? newText.split("\n") : [];
  const dp = Array.from({ length: a.length + 1 }, () => new Array(b.length + 1).fill(0));
  for (let i = 1; i <= a.length; i += 1) {
    for (let j = 1; j <= b.length; j += 1) {
      dp[i][j] = a[i - 1] === b[j - 1] ? dp[i - 1][j - 1] + 1 : Math.max(dp[i - 1][j], dp[i][j - 1]);
    }
  }
  const ops = [];
  let i = a.length;
  let j = b.length;
  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && a[i - 1] === b[j - 1]) {
      ops.push({ type: "equal", line: a[i - 1] });
      i -= 1;
      j -= 1;
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      ops.push({ type: "add", line: b[j - 1] });
      j -= 1;
    } else {
      ops.push({ type: "del", line: a[i - 1] });
      i -= 1;
    }
  }
  ops.reverse();
  const additions = ops.filter((op) => op.type === "add").length;
  const deletions = ops.filter((op) => op.type === "del").length;
  const lines = [`--- a/${path}`, `+++ b/${path}`, `@@ -1,${a.length} +1,${b.length} @@`];
  for (const op of ops) {
    lines.push(`${op.type === "add" ? "+" : op.type === "del" ? "-" : " "}${op.line}`);
  }
  return { patch: lines.join("\n") + "\n", additions, deletions };
}

function parseMultipart(buffer, contentType) {
  const match = /boundary=(?:"([^"]+)"|([^;]+))/i.exec(contentType ?? "");
  const boundary = match?.[1] ?? match?.[2];
  if (!boundary) return { fields: {}, file: null };
  const raw = buffer.toString("latin1");
  const segments = raw.split(`--${boundary}`);
  const fields = {};
  let file = null;
  for (const segment of segments) {
    if (!segment || segment === "--\r\n" || segment === "--" || segment.startsWith("--")) continue;
    const trimmed = segment.replace(/^\r\n/, "").replace(/\r\n$/, "");
    const headerEnd = trimmed.indexOf("\r\n\r\n");
    if (headerEnd === -1) continue;
    const headerText = trimmed.slice(0, headerEnd);
    const bodyText = trimmed.slice(headerEnd + 4).replace(/\r\n$/, "");
    const nameMatch = /name="([^"]+)"/.exec(headerText);
    if (!nameMatch) continue;
    const fieldName = nameMatch[1];
    const filenameMatch = /filename="([^"]*)"/.exec(headerText);
    if (fieldName === "file" || filenameMatch) {
      const typeMatch = /content-type:\s*([^\r\n]+)/i.exec(headerText);
      file = {
        filename: filenameMatch?.[1] ?? "upload",
        contentType: (typeMatch?.[1] ?? "").trim().toLowerCase(),
        data: Buffer.from(bodyText, "latin1"),
      };
    } else {
      fields[fieldName] = bodyText;
    }
  }
  return { fields, file };
}

async function readRawBody(req, maxBytes) {
  const chunks = [];
  let size = 0;
  for await (const chunk of req) {
    size += chunk.length;
    if (size > maxBytes) return { tooLarge: true, buffer: null };
    chunks.push(chunk);
  }
  return { tooLarge: false, buffer: Buffer.concat(chunks) };
}

/* ------------------------------------------------------------------ */
/* Route factory                                                       */
/* ------------------------------------------------------------------ */

export function createWorkspaceApi({
  state,
  sendJson,
  sendError,
  readJson,
  emit,
  now,
  uid,
  parseBodyId,
}) {
  const tokens = new Map();

  function replyJson(res, status, body) {
    sendJson(res, status, body);
    return true;
  }
  function replyError(res, status, code, message, details) {
    sendError(res, status, code, message, details);
    return true;
  }

  function bumpCanvas(projectId, changed) {
    const revision = (state.canvasRevision.get(projectId) ?? 0) + 1;
    state.canvasRevision.set(projectId, revision);
    emit(projectId, "canvas.updated", { revision, changed });
    return revision;
  }

  function bumpCanvasSilently(projectId) {
    const revision = (state.canvasRevision.get(projectId) ?? 0) + 1;
    state.canvasRevision.set(projectId, revision);
    return revision;
  }

  function requireRevision(res, projectId, baseRevision) {
    const current = state.canvasRevision.get(projectId) ?? 0;
    if (typeof baseRevision !== "number" || !Number.isInteger(baseRevision)) {
      replyError(res, 422, "validation_error", "base_revision must be an integer", {
        field: "base_revision",
      });
      return null;
    }
    if (baseRevision !== current) {
      replyError(res, 409, "canvas_revision_conflict", "Canvas revision is stale; reload and retry", {
        base_revision: baseRevision,
        current_revision: current,
      });
      return null;
    }
    return current;
  }

  function ensureAutoNodes(projectId) {
    const project = state.projects.get(projectId);
    if (!project) return;
    const items = state.canvasItems.get(projectId) ?? [];
    const groups = state.canvasGroups.get(projectId) ?? [];
    let changed = false;
    const hasNode = (itemType, refId) =>
      items.some((item) => item.item_type === itemType && item.ref_id === refId);

    const botIds = ["a_milo", "a_nova", "a_pip", "a_scout"];
    botIds.forEach((botId, index) => {
      if (hasNode("bot", botId)) return;
      items.push({
        id: uid("cn"),
        project_id: projectId,
        item_type: "bot",
        ref_id: botId,
        x: 40 + index * 200,
        y: 20,
        width: 180,
        height: 80,
        z_index: 1,
        group_id: null,
        data: {},
        created_at: now(),
        updated_at: now(),
      });
      changed = true;
    });

    const versions = (state.versions.get(projectId) ?? []).filter(
      (version) => version.status === "verified",
    );
    versions.forEach((version, index) => {
      if (hasNode("version", version.id)) return;
      const column = index % 3;
      const row = Math.floor(index / 3);
      items.push({
        id: uid("cn"),
        project_id: projectId,
        item_type: "version",
        ref_id: version.id,
        x: 40 + column * 220,
        y: 130 + row * 140,
        width: 180,
        height: 110,
        z_index: 1,
        group_id: null,
        data: {},
        created_at: now(),
        updated_at: now(),
      });
      changed = true;
    });

    const latestVerified = versions
      .slice()
      .sort((a, b) => b.number - a.number)[0];
    if (latestVerified) {
      const previewNode = items.find((item) => item.item_type === "preview");
      if (!previewNode) {
        items.push({
          id: uid("cn"),
          project_id: projectId,
          item_type: "preview",
          ref_id: latestVerified.id,
          x: 540,
          y: 130,
          width: 200,
          height: 140,
          z_index: 2,
          group_id: null,
          data: {},
          created_at: now(),
          updated_at: now(),
        });
        changed = true;
      } else if (previewNode.ref_id !== latestVerified.id) {
        previewNode.ref_id = latestVerified.id;
        previewNode.updated_at = now();
        changed = true;
      }
    }

    const projectCards = [];
    for (const conversation of state.conversations.values()) {
      if (conversation.project_id !== projectId) continue;
      for (const card of state.cards.get(conversation.id) ?? []) projectCards.push(card);
    }
    projectCards.forEach((card, index) => {
      if (hasNode("card", card.id)) return;
      items.push({
        id: uid("cn"),
        project_id: projectId,
        item_type: "card",
        ref_id: card.id,
        x: 40 + (index % 4) * 200,
        y: 610 + Math.floor(index / 4) * 125,
        width: 180,
        height: 110,
        z_index: 2,
        group_id: null,
        data: {},
        created_at: now(),
        updated_at: now(),
      });
      changed = true;
    });

    state.canvasItems.set(projectId, items);
    state.canvasGroups.set(projectId, groups);
    if (changed) bumpCanvasSilently(projectId);
  }

  function derivedEdges(projectId) {
    const edges = [];
    const items = state.canvasItems.get(projectId) ?? [];
    const versions = state.versions.get(projectId) ?? [];
    const versionIds = new Set(versions.map((version) => version.id));
    for (const version of versions) {
      if (version.parent_version_id && versionIds.has(version.parent_version_id)) {
        edges.push({
          id: `e:version_parent:${version.id}:${version.parent_version_id}`,
          source: { type: "version", id: version.id },
          target: { type: "version", id: version.parent_version_id },
          edge_type: "version_parent",
          label: null,
          derived: true,
        });
      }
    }
    for (const node of items) {
      if (node.item_type === "preview" && versionIds.has(node.ref_id)) {
        edges.push({
          id: `e:preview_version:${node.ref_id}:${node.ref_id}`,
          source: { type: "preview", id: node.ref_id },
          target: { type: "version", id: node.ref_id },
          edge_type: "preview_version",
          label: null,
          derived: true,
        });
      }
    }
    for (const asset of state.assets.values()) {
      if (asset.project_id !== projectId) continue;
      for (const ref of asset.referenced_by_versions ?? []) {
        if (!versionIds.has(ref.id)) continue;
        edges.push({
          id: `e:asset_version:${asset.id}:${ref.id}`,
          source: { type: "asset", id: asset.id },
          target: { type: "version", id: ref.id },
          edge_type: "asset_version",
          label: `用于 V${ref.number ?? "?"}`,
          derived: true,
        });
      }
    }
    for (const conversation of state.conversations.values()) {
      if (conversation.project_id !== projectId) continue;
      for (const card of state.cards.get(conversation.id) ?? []) {
        if (!card.ticket_id) continue;
        edges.push({
          id: `e:card_ticket:${card.id}:${card.ticket_id}`,
          source: { type: "card", id: card.id },
          target: { type: "ticket", id: card.ticket_id },
          edge_type: "card_ticket",
          label: null,
          derived: true,
        });
      }
    }
    return edges;
  }

  function canvasSnapshot(projectId) {
    ensureAutoNodes(projectId);
    const items = (state.canvasItems.get(projectId) ?? [])
      .slice()
      .sort((a, b) => a.z_index - b.z_index || sortByCreated(a, b));
    const groups = (state.canvasGroups.get(projectId) ?? [])
      .slice()
      .sort((a, b) => a.z_index - b.z_index || sortByCreated(a, b));
    return {
      project_id: projectId,
      revision: state.canvasRevision.get(projectId) ?? 0,
      viewport: state.canvasViewport.get(projectId) ?? { x: 0, y: 0, zoom: 1 },
      groups: groups.map(groupView),
      nodes: items.map(nodeView),
      edges: derivedEdges(projectId),
    };
  }

  function placeAssetOnCanvas(asset) {
    const projectId = asset.project_id;
    if (asset.meta?.place_on_canvas === false) return;
    const items = state.canvasItems.get(projectId) ?? [];
    const existing = items.find(
      (item) => item.item_type === "asset" && item.ref_id === asset.id,
    );
    if (existing) return;
    const groups = state.canvasGroups.get(projectId) ?? [];
    let group = asset.meta?.group_id
      ? groups.find((candidate) => candidate.id === asset.meta.group_id)
      : null;
    if (!group) group = groups.find((candidate) => candidate.label === "素材") ?? null;
    if (!group) {
      group = {
        id: uid("cg"),
        project_id: projectId,
        label: "素材",
        x: 40,
        y: 280,
        width: 620,
        height: 300,
        z_index: 0,
        created_at: now(),
        updated_at: now(),
      };
      groups.push(group);
      state.canvasGroups.set(projectId, groups);
    }
    const count = items.filter((item) => item.item_type === "asset").length;
    const node = {
      id: uid("cn"),
      project_id: projectId,
      item_type: "asset",
      ref_id: asset.id,
      x: 60 + (count % 4) * 190,
      y: 316 + Math.floor(count / 4) * 125,
      width: 180,
      height: 110,
      z_index: 2,
      group_id: group.id,
      data: {},
      created_at: now(),
      updated_at: now(),
    };
    items.push(node);
    state.canvasItems.set(projectId, items);
    state.canvasRevision.set(projectId, (state.canvasRevision.get(projectId) ?? 0) + 1);
    emit(projectId, "canvas.updated", {
      revision: state.canvasRevision.get(projectId) ?? 0,
      changed: {
        node_ids: [node.id],
        group_ids: [group.id],
        change: "auto_nodes",
        reason: "asset_ready",
      },
    });
  }

  function setAssetStatus(asset, status, patch = {}) {
    Object.assign(asset, patch, { status, updated_at: now() });
    const job = state.assetJobs.get(asset.id);
    if (job) {
      if (status === "processing") {
        job.status = "running";
        job.started_at = now();
      } else if (status === "ready") {
        job.status = "succeeded";
        job.finished_at = now();
        job.error = null;
      } else if (status === "failed") {
        job.status = patch.jobStatus ?? "failed";
        job.finished_at = now();
        job.error = patch.jobError ?? "mock provider: 生成失败，请重试";
      }
      emit(asset.project_id, "asset_job.updated", { job: jobView(job) });
    }
    if (status === "ready") {
      const content = state.assetContent.get(asset.id);
      if (!content) {
        const png = makePng(320, 200, [176, 70, 25], [250, 246, 241]);
        state.assetContent.set(asset.id, { data: png, mime: "image/png", thumbnail: png });
        asset.mime = "image/png";
        asset.bytes = png.length;
        asset.sha256 = sha256Hex(png);
        asset.width = 320;
        asset.height = 200;
      }
      placeAssetOnCanvas(asset);
    }
    emit(asset.project_id, "asset.updated", { asset: assetView(state, asset) });
  }

  function scheduleAsset(asset, { fail = false } = {}) {
    const token = (tokens.get(asset.id) ?? 0) + 1;
    tokens.set(asset.id, token);
    const active = () => tokens.get(asset.id) === token;
    setTimeout(() => {
      if (!active()) return;
      const current = state.assets.get(asset.id);
      if (!current || current.status !== "pending") return;
      setAssetStatus(current, "processing");
    }, 350);
    setTimeout(() => {
      if (!active()) return;
      const current = state.assets.get(asset.id);
      if (!current || current.status !== "processing") return;
      if (fail) {
        setAssetStatus(current, "failed", {
          jobStatus: "failed",
          jobError: "mock provider: 生成失败，请重试",
        });
        return;
      }
      setAssetStatus(current, "ready");
    }, 1200);
  }

  function findVersion(versionId) {
    for (const versions of state.versions.values()) {
      const version = versions.find((item) => item.id === versionId);
      if (version) return version;
    }
    return null;
  }

  function filesForVersion(version) {
    let files = state.versionFiles.get(version.id);
    if (!files) {
      files = versionFilesFor(version.number);
      state.versionFiles.set(version.id, files);
    }
    return files;
  }

  function normalizeFileContent(content) {
    if (typeof content === "string" && content.endsWith("\n")) return content;
    return `${content}\n`;
  }

  return async function handleWorkspace(req, res, url) {
    const { pathname } = url;
    const method = req.method ?? "GET";

    /* ------------------------- Canvas ------------------------- */
    let match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas$/);
    if (match && method === "GET") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      return replyJson(res, 200, canvasSnapshot(projectId));
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas\/viewport$/);
    if (match && method === "PATCH") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const body = await readJson(req);
      if (requireRevision(res, projectId, body.base_revision) === null) return true;
      const x = Number(body.x);
      const y = Number(body.y);
      const zoom = Number(body.zoom);
      if (!Number.isFinite(x) || !Number.isFinite(y) || x < -100000 || x > 100000 || y < -100000 || y > 100000) {
        return replyError(res, 422, "validation_error", "x/y out of range", { field: "x" });
      }
      if (!Number.isFinite(zoom) || zoom < 0.25 || zoom > 4) {
        return replyError(res, 422, "validation_error", "zoom must be within 0.25..4.0", { field: "zoom" });
      }
      const viewport = { x, y, zoom };
      state.canvasViewport.set(projectId, viewport);
      const revision = bumpCanvas(projectId, { viewport_changed: true, change: "viewport" });
      return replyJson(res, 200, { revision, viewport });
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas\/nodes$/);
    if (match && method === "POST") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const body = await readJson(req);
      if (requireRevision(res, projectId, body.base_revision) === null) return true;
      const allowed = ["version", "preview", "card", "bot", "asset"];
      if (!allowed.includes(body.item_type)) {
        return replyError(res, 422, "item_type_not_supported", "item_type not supported");
      }
      const items = state.canvasItems.get(projectId) ?? [];
      const existing = items.find(
        (item) => item.item_type === body.item_type && item.ref_id === body.ref_id,
      );
      if (existing && body.item_type !== "preview") {
        return replyJson(res, 200, { revision: state.canvasRevision.get(projectId) ?? 0, node: nodeView(existing) });
      }
      if (existing && body.item_type === "preview") {
        existing.ref_id = String(body.ref_id);
        existing.updated_at = now();
        const revision = bumpCanvas(projectId, { node_ids: [existing.id], change: "node_updated" });
        return replyJson(res, 200, { revision, node: nodeView(existing) });
      }
      const node = {
        id: uid("cn"),
        project_id: projectId,
        item_type: body.item_type,
        ref_id: String(body.ref_id),
        x: Number(body.x ?? 0),
        y: Number(body.y ?? 0),
        width: Number(body.width ?? 160),
        height: Number(body.height ?? 100),
        z_index: Number(body.z_index ?? 0),
        group_id: body.group_id ?? null,
        data: body.data && typeof body.data === "object" ? body.data : {},
        created_at: now(),
        updated_at: now(),
      };
      items.push(node);
      state.canvasItems.set(projectId, items);
      const revision = bumpCanvas(projectId, { node_ids: [node.id], change: "node_created" });
      return replyJson(res, 201, { revision, node: nodeView(node) });
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas\/nodes\/([^/]+)$/);
    if (match && method === "PATCH") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const nodeId = parseBodyId(match[2]);
      const body = await readJson(req);
      if (requireRevision(res, projectId, body.base_revision) === null) return true;
      const items = state.canvasItems.get(projectId) ?? [];
      const node = items.find((item) => item.id === nodeId);
      if (!node) return replyError(res, 404, "canvas_node_not_found", "canvas node not found");
      for (const field of ["x", "y", "width", "height", "z_index", "group_id", "data"]) {
        if (field in body && body[field] !== undefined) {
          node[field] = body[field];
        }
      }
      node.updated_at = now();
      const revision = bumpCanvas(projectId, {
        node_ids: [node.id],
        change: "node_updated",
      });
      return replyJson(res, 200, { revision, node: nodeView(node) });
    }
    if (match && method === "DELETE") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const baseRevision = Number(url.searchParams.get("base_revision"));
      if (requireRevision(res, projectId, baseRevision) === null) return true;
      const nodeId = parseBodyId(match[2]);
      const items = state.canvasItems.get(projectId) ?? [];
      const index = items.findIndex((item) => item.id === nodeId);
      if (index === -1) return replyError(res, 404, "canvas_node_not_found", "canvas node not found");
      items.splice(index, 1);
      state.canvasItems.set(projectId, items);
      const revision = bumpCanvas(projectId, { node_ids: [nodeId], change: "node_deleted" });
      return replyJson(res, 200, { revision, deleted_node_id: nodeId });
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas\/groups$/);
    if (match && method === "POST") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const body = await readJson(req);
      if (requireRevision(res, projectId, body.base_revision) === null) return true;
      const label = typeof body.label === "string" ? body.label.trim() : "";
      if (label.length < 1 || label.length > 60) {
        return replyError(res, 422, "validation_error", "label must be 1..60 chars", { field: "label" });
      }
      const group = {
        id: uid("cg"),
        project_id: projectId,
        label,
        x: Number(body.x ?? 0),
        y: Number(body.y ?? 0),
        width: Number(body.width ?? 300),
        height: Number(body.height ?? 200),
        z_index: Number(body.z_index ?? 0),
        created_at: now(),
        updated_at: now(),
      };
      const groups = state.canvasGroups.get(projectId) ?? [];
      groups.push(group);
      state.canvasGroups.set(projectId, groups);
      const revision = bumpCanvas(projectId, { group_ids: [group.id], change: "group_created" });
      return replyJson(res, 201, { revision, group: groupView(group) });
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/canvas\/groups\/([^/]+)$/);
    if (match && method === "PATCH") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const groupId = parseBodyId(match[2]);
      const body = await readJson(req);
      if (requireRevision(res, projectId, body.base_revision) === null) return true;
      const groups = state.canvasGroups.get(projectId) ?? [];
      const group = groups.find((item) => item.id === groupId);
      if (!group) return replyError(res, 404, "canvas_group_not_found", "canvas group not found");
      for (const field of ["label", "x", "y", "width", "height", "z_index"]) {
        if (field in body && body[field] !== undefined) group[field] = body[field];
      }
      group.updated_at = now();
      const revision = bumpCanvas(projectId, { group_ids: [group.id], change: "group_updated" });
      return replyJson(res, 200, { revision, group: groupView(group) });
    }
    if (match && method === "DELETE") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const baseRevision = Number(url.searchParams.get("base_revision"));
      if (requireRevision(res, projectId, baseRevision) === null) return true;
      const groupId = parseBodyId(match[2]);
      const groups = state.canvasGroups.get(projectId) ?? [];
      const index = groups.findIndex((item) => item.id === groupId);
      if (index === -1) return replyError(res, 404, "canvas_group_not_found", "canvas group not found");
      groups.splice(index, 1);
      state.canvasGroups.set(projectId, groups);
      const items = state.canvasItems.get(projectId) ?? [];
      const ungrouped = [];
      for (const item of items) {
        if (item.group_id === groupId) {
          item.group_id = null;
          ungrouped.push(item.id);
        }
      }
      const revision = bumpCanvas(projectId, { group_ids: [groupId], change: "group_deleted" });
      return replyJson(res, 200, {
        revision,
        deleted_group_id: groupId,
        ungrouped_node_ids: ungrouped,
      });
    }

    /* ------------------------- Assets ------------------------- */
    match = pathname.match(/^\/api\/projects\/([^/]+)\/assets$/);
    if (match && method === "GET") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const kind = url.searchParams.get("kind");
      const source = url.searchParams.get("source");
      const status = url.searchParams.get("status");
      const includeArchived = url.searchParams.get("include_archived") === "true";
      const items = [...state.assets.values()]
        .filter((asset) => asset.project_id === projectId)
        .filter((asset) => includeArchived || asset.status !== "archived")
        .filter((asset) => !kind || asset.kind === kind)
        .filter((asset) => !source || asset.source === source)
        .filter((asset) => !status || asset.status === status)
        .sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""))
        .map((asset) => assetView(state, asset));
      return replyJson(res, 200, { items, next_cursor: null });
    }
    if (match && method === "POST") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const contentType = req.headers["content-type"] ?? "";
      if (!String(contentType).toLowerCase().startsWith("multipart/form-data")) {
        return replyError(res, 400, "bad_request", "multipart/form-data file is required");
      }
      const raw = await readRawBody(req, ASSET_MAX_BYTES + 1024 * 1024);
      if (raw.tooLarge) return replyError(res, 413, "file_too_large", "File exceeds 25MB limit");
      const parsed = parseMultipart(raw.buffer, String(contentType));
      if (!parsed.file) return replyError(res, 400, "bad_request", "file is required", { field: "file" });
      const ext = (parsed.file.filename.split(".").pop() ?? "").toLowerCase();
      const mime = parsed.file.contentType && parsed.file.contentType !== "application/octet-stream"
        ? parsed.file.contentType
        : MIME_BY_EXT[ext] ?? "";
      if (REJECTED_EXT.has(ext) || !ALLOWED_MIMES.has(mime)) {
        return replyError(
          res,
          415,
          "unsupported_media_type",
          "Unsupported media type; SVG/HTML/JS are rejected",
        );
      }
      if (parsed.file.data.length > ASSET_MAX_BYTES) {
        return replyError(res, 413, "file_too_large", "File exceeds 25MB limit");
      }
      const placeOnCanvas = parsed.fields.place_on_canvas !== "false";
      const requestedGroup = parsed.fields.group_id || null;
      if (requestedGroup) {
        const groupExists = (state.canvasGroups.get(projectId) ?? []).some(
          (group) => group.id === requestedGroup,
        );
        if (!groupExists) {
          return replyError(res, 404, "canvas_group_not_found", "canvas group not found");
        }
      }
      const assetId = uid("as");
      const kind =
        mime.startsWith("image/") ? "image" :
        mime.startsWith("video/") ? "video" :
        mime.startsWith("audio/") ? "audio" : "text";
      const asset = {
        id: assetId,
        project_id: projectId,
        kind,
        source: "upload",
        status: "pending",
        original_filename: parsed.file.filename,
        mime,
        bytes: parsed.file.data.length,
        sha256: sha256Hex(parsed.file.data),
        width: kind === "image" ? 640 : kind === "video" ? 640 : null,
        height: kind === "image" ? 420 : kind === "video" ? 360 : null,
        duration_ms: kind === "video" ? 12000 : kind === "audio" ? 45000 : null,
        meta: {
          purpose: parsed.fields.purpose || "canvas",
          place_on_canvas: placeOnCanvas,
          group_id: requestedGroup,
          prompt: null,
          provider: null,
          model: null,
        },
        created_by: "owner",
        created_by_agent_id: null,
        ticket_id: null,
        run_id: null,
        referenced_by_versions: [],
        archived_at: null,
        created_at: now(),
        updated_at: now(),
      };
      let textSnapshot = null;
      if (kind === "text") {
        textSnapshot = parsed.file.data.toString("utf8").slice(0, 256 * 1024);
        asset.meta.text = textSnapshot;
        asset.meta.has_text = parsed.file.data.length <= 256 * 1024;
      }
      const contentRecord = {
        data: parsed.file.data,
        mime,
        thumbnail: null,
        text: textSnapshot,
      };
      state.assets.set(assetId, asset);
      const job = {
        id: uid("aj"),
        project_id: projectId,
        asset_id: assetId,
        type: "upload_process",
        provider_config_id: null,
        prompt: null,
        params: {},
        status: "queued",
        error: null,
        attempts: 1,
        started_at: null,
        finished_at: null,
        created_at: now(),
      };
      state.assetJobs.set(assetId, job);
      state.assetContent.set(assetId, contentRecord);
      emit(projectId, "asset.created", { asset: assetView(state, asset) });
      emit(projectId, "asset_job.created", { job: jobView(job) });
      scheduleAsset(asset);
      return replyJson(res, 202, { asset: assetView(state, asset), job_id: job.id });
    }

    match = pathname.match(/^\/api\/projects\/([^/]+)\/assets\/generate$/);
    if (match && method === "POST") {
      const projectId = parseBodyId(match[1]);
      if (!state.projects.has(projectId)) {
        return replyError(res, 404, "project_not_found", "project not found");
      }
      const body = await readJson(req);
      const kind = body.kind;
      if (kind !== "image" && kind !== "video") {
        return replyError(res, 422, "validation_error", "kind must be image or video", { field: "kind" });
      }
      const prompt = typeof body.prompt === "string" ? body.prompt.trim() : "";
      if (prompt.length < 1 || prompt.length > 4000) {
        return replyError(res, 422, "validation_error", "prompt must be 1..4000 characters", { field: "prompt" });
      }
      const placeOnCanvas = body.place_on_canvas !== false;
      const assetId = uid("as");
      const asset = {
        id: assetId,
        project_id: projectId,
        kind,
        source: "aigc",
        status: "pending",
        original_filename: null,
        mime: null,
        bytes: 0,
        sha256: null,
        width: null,
        height: null,
        duration_ms: null,
        meta: {
          purpose: "canvas",
          place_on_canvas: placeOnCanvas,
          group_id: body.group_id ?? null,
          prompt,
          provider: "mock",
          model: "mock-media-v1",
          params: body.params ?? {},
        },
        created_by: "owner",
        created_by_agent_id: null,
        ticket_id: null,
        run_id: null,
        referenced_by_versions: [],
        archived_at: null,
        created_at: now(),
        updated_at: now(),
      };
      state.assets.set(assetId, asset);
      const job = {
        id: uid("aj"),
        project_id: projectId,
        asset_id: assetId,
        type: kind === "image" ? "generate_image" : "generate_video",
        provider_config_id: body.provider_config_id ?? null,
        prompt,
        params: body.params ?? {},
        status: "queued",
        error: null,
        attempts: 1,
        started_at: null,
        finished_at: null,
        created_at: now(),
      };
      state.assetJobs.set(assetId, job);
      emit(projectId, "asset.created", { asset: assetView(state, asset) });
      emit(projectId, "asset_job.created", { job: jobView(job) });
      const shouldFail = /fail|失败/i.test(prompt);
      scheduleAsset(asset, { fail: shouldFail });
      return replyJson(res, 202, { asset: assetView(state, asset), job_id: job.id });
    }

    match = pathname.match(/^\/api\/assets\/([^/]+)$/);
    if (match && method === "GET") {
      const asset = state.assets.get(parseBodyId(match[1]));
      if (!asset) return replyError(res, 404, "asset_not_found", "asset not found");
      return replyJson(res, 200, assetView(state, asset));
    }

    match = pathname.match(/^\/api\/assets\/([^/]+)\/content$/);
    if (match && method === "GET") {
      const assetId = parseBodyId(match[1]);
      const asset = state.assets.get(assetId);
      const content = state.assetContent.get(assetId);
      if (!asset || !content) {
        return replyError(res, 404, "asset_not_found", "asset not found");
      }
      const data = content.data;
      const total = data.length;
      const etag = `"${sha256Hex(data)}"`;
      const headers = {
        "Content-Type": content.mime || asset.mime || "application/octet-stream",
        "Cache-Control": "private, max-age=3600",
        "Accept-Ranges": "bytes",
        ETag: etag,
      };
      const range = req.headers.range;
      if (range && range.startsWith("bytes=")) {
        const [startText, endText] = String(range).slice(6).split("-");
        const start = startText ? Number(startText) : 0;
        const end = endText ? Math.min(Number(endText), total - 1) : total - 1;
        if (!Number.isFinite(start) || start < 0 || start >= total || end < start) {
          res.writeHead(416, { "Content-Range": `bytes */${total}` });
          res.end();
          return true;
        }
        const chunk = data.subarray(start, end + 1);
        res.writeHead(206, {
          ...headers,
          "Content-Range": `bytes ${start}-${end}/${total}`,
          "Content-Length": String(chunk.length),
        });
        res.end(chunk);
        return true;
      }
      res.writeHead(200, { ...headers, "Content-Length": String(total) });
      res.end(data);
      return true;
    }

    match = pathname.match(/^\/api\/assets\/([^/]+)\/thumbnail$/);
    if (match && method === "GET") {
      const assetId = parseBodyId(match[1]);
      const asset = state.assets.get(assetId);
      const content = state.assetContent.get(assetId);
      if (!asset) return replyError(res, 404, "asset_not_found", "asset not found");
      const thumbnail = content?.thumbnail;
      if (!thumbnail) {
        return replyError(res, 404, "thumbnail_not_available", "thumbnail not available");
      }
      res.writeHead(200, {
        "Content-Type": "image/png",
        "Cache-Control": "private, max-age=3600",
        "Content-Length": String(thumbnail.length),
      });
      res.end(thumbnail);
      return true;
    }

    match = pathname.match(/^\/api\/assets\/([^/]+)\/retry$/);
    if (match && method === "POST") {
      const asset = state.assets.get(parseBodyId(match[1]));
      if (!asset) return replyError(res, 404, "asset_not_found", "asset not found");
      if (asset.status !== "failed") {
        return replyError(res, 409, "asset_not_retryable", "asset is not failed");
      }
      const previousJob = state.assetJobs.get(asset.id);
      const job = {
        id: uid("aj"),
        project_id: asset.project_id,
        asset_id: asset.id,
        type: previousJob?.type ?? "upload_process",
        provider_config_id: previousJob?.provider_config_id ?? null,
        prompt: previousJob?.prompt ?? null,
        params: previousJob?.params ?? {},
        status: "queued",
        error: null,
        attempts: (previousJob?.attempts ?? 1) + 1,
        started_at: null,
        finished_at: null,
        created_at: now(),
      };
      state.assetJobs.set(asset.id, job);
      asset.status = "pending";
      asset.updated_at = now();
      emit(asset.project_id, "asset.updated", { asset: assetView(state, asset) });
      emit(asset.project_id, "asset_job.created", { job: jobView(job) });
      scheduleAsset(asset, { fail: false });
      return replyJson(res, 202, { asset: assetView(state, asset), job_id: job.id });
    }

    match = pathname.match(/^\/api\/assets\/([^/]+)\/cancel$/);
    if (match && method === "POST") {
      const asset = state.assets.get(parseBodyId(match[1]));
      if (!asset) return replyError(res, 404, "asset_not_found", "asset not found");
      const active = asset.status === "pending" || asset.status === "processing";
      if (active) {
        tokens.set(asset.id, (tokens.get(asset.id) ?? 0) + 1);
        setAssetStatus(asset, "failed", {
          jobStatus: "cancelled",
          jobError: "cancelled",
        });
      }
      return replyJson(res, active ? 202 : 200, { asset: assetView(state, asset) });
    }

    /* -------------------- Version files / diff ---------------- */
    match = pathname.match(/^\/api\/versions\/([^/]+)\/files$/);
    if (match && method === "GET") {
      const version = findVersion(parseBodyId(match[1]));
      if (!version) return replyError(res, 404, "version_not_found", "version not found");
      const files = filesForVersion(version);
      let totalBytes = 0;
      const items = Object.keys(files)
        .sort()
        .map((path) => {
          const raw = Buffer.from(files[path], "utf8");
          totalBytes += raw.length;
          return { path, bytes: raw.length, sha256: sha256Hex(raw) };
        });
      return replyJson(res, 200, {
        version_id: version.id,
        items,
        file_count: items.length,
        total_bytes: totalBytes,
      });
    }

    match = pathname.match(/^\/api\/versions\/([^/]+)\/files\/(.+)$/);
    if (match && method === "GET") {
      const version = findVersion(parseBodyId(match[1]));
      if (!version) return replyError(res, 404, "version_not_found", "version not found");
      const path = decodeURIComponent(match[2]);
      const files = filesForVersion(version);
      if (!(path in files)) return replyError(res, 404, "file_not_found", "File not found");
      const content = files[path];
      const raw = Buffer.from(content, "utf8");
      return replyJson(res, 200, {
        version_id: version.id,
        path,
        content,
        bytes: raw.length,
        sha256: sha256Hex(raw),
        language: languageForPath(path),
      });
    }

    match = pathname.match(/^\/api\/versions\/([^/]+)\/diff$/);
    if (match && method === "GET") {
      const version = findVersion(parseBodyId(match[1]));
      if (!version) return replyError(res, 404, "version_not_found", "version not found");
      const againstParam = url.searchParams.get("against");
      let base = null;
      if (againstParam) {
        base = findVersion(againstParam);
        if (!base || base.project_id !== version.project_id) {
          return replyError(res, 404, "version_not_found", "against version not found");
        }
      } else if (version.parent_version_id) {
        base = findVersion(version.parent_version_id);
      }
      const oldFiles = base ? filesForVersion(base) : {};
      const newFiles = filesForVersion(version);
      const entries = [];
      const paths = [...new Set([...Object.keys(oldFiles), ...Object.keys(newFiles)])].sort();
      for (const path of paths) {
        const inOld = path in oldFiles;
        const inNew = path in newFiles;
        let status;
        let oldContent = "";
        let newContent = "";
        if (!inOld) {
          status = "added";
          newContent = newFiles[path];
        } else if (!inNew) {
          status = "deleted";
          oldContent = oldFiles[path];
        } else {
          oldContent = normalizeFileContent(oldFiles[path]);
          newContent = normalizeFileContent(newFiles[path]);
          if (oldContent === newContent) continue;
          status = "modified";
        }
        const diff = lineDiff(path, oldContent, newContent);
        entries.push({
          path,
          status,
          additions: diff.additions,
          deletions: diff.deletions,
          patch: diff.patch,
        });
      }
      return replyJson(res, 200, {
        version_id: version.id,
        against_version_id: base ? base.id : null,
        files: entries,
        additions: entries.reduce((sum, entry) => sum + entry.additions, 0),
        deletions: entries.reduce((sum, entry) => sum + entry.deletions, 0),
        truncated: false,
      });
    }

    return false;
  };
}
