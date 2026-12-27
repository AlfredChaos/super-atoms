import type { FileNode } from "@/components/ai-elements/file-tree";
import type { ChatTurn } from "@/components/ai-elements/message";

export const DEMO_FILE_TREE: FileNode[] = [
  {
    type: "folder",
    name: "src",
    path: "src",
    children: [
      { type: "file", name: "App.tsx", path: "src/App.tsx" },
      { type: "file", name: "styles.css", path: "src/styles.css" },
      {
        type: "folder",
        name: "components",
        path: "src/components",
        children: [
          { type: "file", name: "Hero.tsx", path: "src/components/Hero.tsx" },
          { type: "file", name: "Menu.tsx", path: "src/components/Menu.tsx" },
        ],
      },
    ],
  },
  { type: "file", name: "README.md", path: "README.md" },
  { type: "file", name: "package.json", path: "package.json" },
];

export interface DemoCodeFile {
  path: string;
  language: "tsx" | "css" | "markdown" | "json";
  previous: string;
  current: string;
}

export const DEMO_CODE_FILES: DemoCodeFile[] = [
  {
    path: "src/components/Hero.tsx",
    language: "tsx",
    previous: `export function Hero() {
  return (
    <section className="hero">
      <h1>山野咖啡</h1>
      <p>把山野的风味带进城市。</p>
    </section>
  )
}
`,
    current: `import heroView from "../assets/hero-view.jpg"

export function Hero() {
  return (
    <section className="hero">
      <img src={heroView} alt="山野咖啡门店" />
      <div className="hero-copy">
        <h1>山野咖啡</h1>
        <p>把山野的风味带进城市。</p>
        <a className="cta" href="#menu">查看秋季菜单</a>
      </div>
    </section>
  )
}
`,
  },
  {
    path: "src/styles.css",
    language: "css",
    previous: `.hero {
  padding: 48px 24px;
  background: #faf6f1;
}

.hero h1 {
  font-size: 40px;
}

.cta {
  display: inline-block;
  margin-top: 16px;
  border-radius: 999px;
  background: #b04619;
  color: #fff;
}
`,
    current: `.hero {
  position: relative;
  padding: 72px 24px;
  background: #faf6f1;
}

.hero img {
  width: 100%;
  border-radius: 12px;
  object-fit: cover;
}

.hero h1 {
  font-size: 48px;
  letter-spacing: -0.02em;
}

.cta {
  display: inline-block;
  margin-top: 16px;
  padding: 10px 20px;
  border-radius: 999px;
  background: #b04619;
  color: #fff;
  text-decoration: none;
}
`,
  },
  {
    path: "README.md",
    language: "markdown",
    previous: `# 山野咖啡

静态品牌官网。
`,
    current: `# 山野咖啡

静态品牌官网（Vite + React）。

## 路由

- \`/\` 首页
- \`/menu\` 菜单
`,
  },
];

export const DEMO_CHAT_TURNS: ChatTurn[] = [
  {
    id: "m1",
    role: "user",
    text: "把首页的 hero 换成门店照片，并加一个「查看秋季菜单」按钮。",
  },
  {
    id: "m2",
    role: "assistant",
    text: "好的，我会先确认门店素材是否已进入项目，然后修改 Hero 组件与样式。",
  },
];
