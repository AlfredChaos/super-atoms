// W7 visual regression + UI interaction checks against the live deployment.
// Fresh anonymous owner, 1440x900, no LLM calls.
//   node scripts/e2e/live-visual-ui.mjs
import fs from "node:fs";
import path from "node:path";

import {
  BASE,
  EVIDENCE_DIR,
  VISUAL_DIR,
  bodyText,
  createRecorder,
  ensureDir,
  fetchJson,
  goto,
  launchBrowser,
  openFreshPage,
  shot,
  sleep,
} from "./lib.mjs";

const rec = createRecorder("ui-visual-checks.json");
const browser = await launchBrowser();
const { context, page, logs } = await openFreshPage(browser);
const routeErrors = {};

function resetErrors() {
  logs.consoleErrors.length = 0;
  logs.pageErrors.length = 0;
  logs.httpErrors.length = 0;
  logs.requestFailures.length = 0;
}

function collectErrors(label) {
  routeErrors[label] = {
    consoleErrors: [...logs.consoleErrors],
    pageErrors: [...logs.pageErrors],
    httpErrors: [...logs.httpErrors],
    requestFailures: [...logs.requestFailures],
  };
  resetErrors();
}

try {
  // ---------- Home ----------
  resetErrors();
  await goto(page, "/", '[data-testid="home-page"]');
  await sleep(800);
  await shot(page, VISUAL_DIR, "01-home-1440x900.png");
  const homeMetrics = await page.evaluate(() => {
    const root = getComputedStyle(document.documentElement);
    const body = getComputedStyle(document.body);
    const nav = document.querySelector('[aria-label="全局导航"]');
    const mark = nav?.querySelector("svg");
    return {
      title: document.title,
      heading: document.querySelector("h1")?.innerText?.trim() ?? null,
      kicker: document.querySelector('[data-testid="home-page"] p')?.innerText?.trim() ?? null,
      placeholder: document.querySelector("#home-prompt")?.getAttribute("placeholder") ?? null,
      navWidth: nav ? Math.round(nav.getBoundingClientRect().width) : null,
      navBg: nav ? getComputedStyle(nav).backgroundColor : null,
      bodyFont: body.fontFamily,
      bodyFontSize: body.fontSize,
      bodyBg: body.backgroundColor,
      tokens: {
        bg: root.getPropertyValue("--bg").trim(),
        sidebarBg: root.getPropertyValue("--sidebar-bg").trim(),
        accent: root.getPropertyValue("--accent").trim(),
        fontSans: root.getPropertyValue("--font-sans").trim(),
        radiusLg: root.getPropertyValue("--radius-lg").trim(),
      },
      brandSvgViewBox: mark?.getAttribute("viewBox") ?? null,
      horizontalOverflow: document.documentElement.scrollWidth - window.innerWidth,
      submitLabel: document.querySelector('button[aria-label="发送需求"]')?.getAttribute("aria-label") ?? null,
      footerIdentity: document.querySelector('[aria-label="全局导航"]')?.innerText?.split("\n").slice(-4).join(" | "),
      text: document.body.innerText.slice(0, 600),
    };
  });
  rec.record("home-metrics", "captured home layout metrics", homeMetrics);
  collectErrors("home");

  const session = await fetchJson(page, "/api/session");
  const defaultProjectId =
    session.body?.default_project_id ??
    session.body?.default_project?.id ??
    session.body?.projects?.[0]?.id ??
    null;
  rec.record("session", "fresh anonymous owner bootstrap", {
    status: session.status,
    defaultProjectId,
    projects: (session.body?.projects ?? []).map((p) => ({ id: p.id, name: p.name, key: p.key })),
  });

  // ---------- Projects list ----------
  await goto(page, "/projects", '[data-testid="projects-page"]');
  await sleep(700);
  await shot(page, VISUAL_DIR, "03-projects-1440x900.png");
  const projectsText = await bodyText(page);
  rec.record("projects-list", "projects page loaded", {
    overflow: await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
    heading: await page.locator('[data-testid="projects-page"] h1').first().innerText().catch(() => null),
    sample: projectsText.slice(0, 400),
  });

  // Select inside the create-project form (inputs row above it): dropdown must
  // anchor below the trigger and not overlap the input rows above.
  const newProjectBtn = page.getByRole("button", { name: /新建项目/ }).first();
  if (await newProjectBtn.count()) {
    await newProjectBtn.click();
    await page.waitForSelector('[data-testid="projects-create-form"]', { timeout: 8000 });
    const trigger = page.locator('[data-testid="projects-create-form"] [role="combobox"]').first();
    if (await trigger.count()) {
      await trigger.scrollIntoViewIfNeeded();
      await trigger.click();
      await page.waitForSelector('[data-slot="select-content"]', { timeout: 5000 });
      await sleep(200);
      const selectInfo = await page.evaluate(() => {
        const list = document.querySelector('[data-slot="select-content"]');
        const triggerEl = document.querySelector('[data-testid="projects-create-form"] [role="combobox"]');
        const listRect = list?.getBoundingClientRect();
        const triggerRect = triggerEl?.getBoundingClientRect();
        let overlappingInputs = 0;
        if (listRect) {
          for (const input of document.querySelectorAll('[data-testid="projects-create-form"] input')) {
            const r = input.getBoundingClientRect();
            if (r.bottom > listRect.top && r.top < listRect.bottom && r.right > listRect.left && r.left < listRect.right) {
              overlappingInputs += 1;
            }
          }
        }
        return {
          listRect: listRect && { top: listRect.top, left: listRect.left, width: listRect.width, height: listRect.height },
          triggerRect: triggerRect && { top: triggerRect.top, left: triggerRect.left, bottom: triggerRect.bottom, width: triggerRect.width },
          gapBelowTrigger: listRect && triggerRect ? Math.round(listRect.top - triggerRect.bottom) : null,
          dxFromTrigger: listRect && triggerRect ? Math.round(listRect.left - triggerRect.left) : null,
          overlappingInputs,
          styles: list
            ? {
                position: getComputedStyle(list).position,
                zIndex: getComputedStyle(list).zIndex,
                bg: getComputedStyle(list).backgroundColor,
              }
            : null,
        };
      });
      await shot(page, EVIDENCE_DIR, "ui-select-projects-form.png");
      rec.record("select-projects-form", "project create form priority Select opens below trigger", selectInfo);
      await page.keyboard.press("Escape");
    }
    await page.keyboard.press("Escape").catch(() => {});
  }
  collectErrors("projects");

  // ---------- Project detail ----------
  if (defaultProjectId) {
    await goto(page, `/projects/${defaultProjectId}`, '[data-testid="project-detail-page"]');
    await sleep(900);
    await shot(page, VISUAL_DIR, "04-project-detail-1440x900.png");
    const detailText = await bodyText(page);
    rec.record("project-detail", "default project detail page loaded", {
      overflow: await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth),
      hasBackgroundSection: await page.locator('[data-testid="project-background"]').count(),
      backgroundText: await page.locator('[data-testid="project-background-text"]').first().innerText().catch(() => null),
      sample: detailText.slice(0, 500),
    });
    collectErrors("project-detail");

    // ---------- Workbench (chat + right overview) ----------
    await goto(page, `/projects/${defaultProjectId}/workspace`, '[data-testid="workspace-page"]');
    await sleep(1200);
    await shot(page, VISUAL_DIR, "02-workbench-1440x900.png");
    const workbenchMetrics = await page.evaluate(() => {
      const pane = document.querySelector('[data-testid="workspace-pane"]');
      const chat = document.querySelector('[data-testid="chat-pane"]');
      const collapse = document.querySelector('[data-testid="workspace-collapse"]');
      const cs = collapse ? getComputedStyle(collapse) : null;
      const svg = collapse?.querySelector("svg");
      const tabs = [...document.querySelectorAll('[data-testid="workspace-tabs"] [role="tab"]')].map((el) => ({
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      }));
      return {
        overflow: document.documentElement.scrollWidth - window.innerWidth,
        paneWidth: pane ? Math.round(pane.getBoundingClientRect().width) : null,
        chatWidth: chat ? Math.round(chat.getBoundingClientRect().width) : null,
        workspaceTabs: tabs,
        collapseButton: collapse
          ? {
              ariaLabel: collapse.getAttribute("aria-label"),
              background: cs.backgroundColor,
              borderTopWidth: cs.borderTopWidth,
              borderRightWidth: cs.borderRightWidth,
              boxShadow: cs.boxShadow,
              width: Math.round(collapse.getBoundingClientRect().width),
              height: Math.round(collapse.getBoundingClientRect().height),
              svg: svg?.outerHTML ?? null,
            }
          : null,
        rightPaneState: pane?.getAttribute("data-state") ?? null,
        botAvatars: [...document.querySelectorAll('[data-testid="bot-avatar"]')].map((el) => ({
          agent: el.getAttribute("data-agent"),
          fill: getComputedStyle(el).fill,
          border: getComputedStyle(el).borderTopWidth,
          radius: getComputedStyle(el).borderRadius,
        })),
        cardKinds: [...document.querySelectorAll("[data-card-kind]")].map((el) => el.getAttribute("data-card-kind")),
        bodyHasDecisionText: document.body.innerText.includes("准入决策"),
      };
    });
    rec.record("workbench-metrics", "workbench layout, tabs, right-collapse icon and avatars", workbenchMetrics);

    // Right pane collapse / expand / maximize
    await page.locator('[data-testid="workspace-collapse"]').click();
    await page.waitForSelector('[data-testid="workspace-expand-right"]', { timeout: 5000 });
    await sleep(300);
    const collapsedInfo = await page.evaluate(() => {
      const expand = document.querySelector('[data-testid="workspace-expand-right"]');
      const cs = expand ? getComputedStyle(expand) : null;
      return {
        panePresent: Boolean(document.querySelector('[data-testid="workspace-pane"]')),
        expand: expand
          ? {
              ariaLabel: expand.getAttribute("aria-label"),
              title: expand.getAttribute("title"),
              background: cs.backgroundColor,
              borderTopWidth: cs.borderTopWidth,
              width: Math.round(expand.getBoundingClientRect().width),
              svg: expand.querySelector("svg")?.outerHTML ?? null,
            }
          : null,
      };
    });
    await shot(page, EVIDENCE_DIR, "ui-right-collapsed.png");
    rec.record("right-collapse", "right pane collapses and shows expand control", collapsedInfo);
    await page.locator('[data-testid="workspace-expand-right"]').click();
    await page.waitForSelector('[data-testid="workspace-pane"]', { timeout: 5000 });
    await sleep(300);
    const reopened = await page.locator('[data-testid="workspace-pane"]').getAttribute("data-state");
    await page.locator('[data-testid="workspace-maximize"]').click();
    await sleep(400);
    const maximized = await page.locator('[data-testid="workspace-pane"]').getAttribute("data-state");
    const chatHidden = await page.locator('[data-testid="chat-pane"]').count();
    await shot(page, EVIDENCE_DIR, "ui-right-maximized.png");
    await page.locator('[data-testid="workspace-maximize"]').click();
    await sleep(300);
    rec.record("right-expand-maximize", "right pane reopen and maximize round-trip", {
      reopenedState: reopened,
      maximizedState: maximized,
      chatCountWhileMaximized: chatHidden,
      restoredState: await page.locator('[data-testid="workspace-pane"]').getAttribute("data-state"),
    });

    // Left sidebar collapse + reload persistence
    const navBefore = await page.locator('[aria-label="全局导航"]').boundingBox();
    await page.locator('[aria-label="折叠侧边栏"]').click().catch(async () => {
      await page.locator('[aria-label="折叠侧边栏"]').first().click();
    });
    await sleep(500);
    const navCollapsed = await page.locator('[aria-label="全局导航"]').boundingBox();
    const storedCollapsed = await page.evaluate(() => localStorage.getItem("sa.layout.sidebarCollapsed"));
    await shot(page, EVIDENCE_DIR, "ui-left-collapsed.png");
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="workspace-page"]', { timeout: 15000 });
    await sleep(700);
    const navAfterReload = await page.locator('[aria-label="全局导航"]').boundingBox();
    const expandLeft = page.locator('[aria-label="展开侧边栏"]');
    const expandLeftVisible = await expandLeft.count();
    if (expandLeftVisible) {
      await expandLeft.first().click();
      await sleep(400);
    }
    const navRestored = await page.locator('[aria-label="全局导航"]').boundingBox();
    rec.record("left-collapse", "left sidebar collapse persists across reload", {
      widthBefore: navBefore ? Math.round(navBefore.width) : null,
      widthCollapsed: navCollapsed ? Math.round(navCollapsed.width) : null,
      storedCollapsed,
      expandButtonAfterReload: expandLeftVisible,
      widthAfterReload: navAfterReload ? Math.round(navAfterReload.width) : null,
      widthRestored: navRestored ? Math.round(navRestored.width) : null,
    });

    // Conversation tabs: new / switch / close / reload
    await page.waitForSelector('[data-testid="conversation-tabs"]', { timeout: 10000 });
    await sleep(500);
    const tabsBefore = await page.locator('[data-testid="conversation-tabs"] [role="tab"]').evaluateAll((els) =>
      els.map((el) => ({
        id: el.getAttribute("data-conversation-id"),
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      })),
    );
    const newConversationBtn = page.locator('[data-testid="chat-pane"] [aria-label="新建会话"]');
    const realTabsBefore = tabsBefore.filter((tab) => tab.id !== "__pending__").length;
    await newConversationBtn.click();
    await page.waitForFunction(
      (n) => {
        const real = [...document.querySelectorAll('[data-testid="conversation-tabs"] [role="tab"]')].filter(
          (el) => el.getAttribute("data-conversation-id") !== "__pending__",
        );
        return real.length > n;
      },
      realTabsBefore,
      { timeout: 15000 },
    );
    await sleep(500);
    const tabsAfterNew = await page.locator('[data-testid="conversation-tabs"] [role="tab"]').evaluateAll((els) =>
      els.map((el) => ({
        id: el.getAttribute("data-conversation-id"),
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      })),
    );
    const newTab = tabsAfterNew.find((tab) => !tabsBefore.some((old) => old.id === tab.id));
    await shot(page, EVIDENCE_DIR, "ui-new-conversation.png");
    const urlAfterNew = page.url();

    // Create a second conversation when only one tab exists so close is testable
    if (tabsAfterNew.filter((tab) => tab.id !== "__pending__").length < 2) {
      const countBefore = tabsAfterNew.filter((tab) => tab.id !== "__pending__").length;
      await newConversationBtn.click();
      await page.waitForFunction(
        (n) =>
          [...document.querySelectorAll('[data-testid="conversation-tabs"] [role="tab"]')].filter(
            (el) => el.getAttribute("data-conversation-id") !== "__pending__",
          ).length > n,
        countBefore,
        { timeout: 15000 },
      );
      await sleep(500);
    }
    const tabsBeforeSwitch = await page.locator('[data-testid="conversation-tabs"] [role="tab"]').evaluateAll((els) =>
      els.map((el) => ({
        id: el.getAttribute("data-conversation-id"),
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      })),
    );
    // Switch to a non-selected tab
    const switchTarget = tabsBeforeSwitch.find((tab) => !tab.selected && tab.id !== "__pending__");
    let selectedAfterSwitch = null;
    let urlAfterSwitch = null;
    if (switchTarget?.id) {
      await page.locator(`[data-testid="conversation-tabs"] [data-conversation-id="${switchTarget.id}"]`).click();
      await sleep(600);
      selectedAfterSwitch = await page
        .locator('[data-testid="conversation-tabs"] [role="tab"][aria-selected="true"]')
        .getAttribute("data-conversation-id");
      urlAfterSwitch = new URL(page.url()).searchParams.get("conversation");
    }

    // Close a non-selected tab and confirm it is removed from the tab strip
    // (the conversation itself stays in the project; close is session-scoped).
    const closeTarget =
      tabsBeforeSwitch.find((tab) => !tab.selected && tab.id !== selectedAfterSwitch && tab.id !== "__pending__") ??
      tabsBeforeSwitch.find((tab) => tab.id !== selectedAfterSwitch && tab.id !== "__pending__") ??
      tabsBeforeSwitch[tabsBeforeSwitch.length - 1];
    let closeWorked = null;
    let closedStillInApi = null;
    if (closeTarget?.id && tabsBeforeSwitch.length > 1) {
      await page.locator(`[data-testid="close-conversation-${closeTarget.id}"]`).click();
      await sleep(600);
      closeWorked =
        (await page.locator(`[data-testid="conversation-tabs"] [data-conversation-id="${closeTarget.id}"]`).count()) === 0;
      const deleteCalls = logs.apiCalls.filter((c) => c.method === "DELETE" && c.url.includes("/conversations/"));
      closedStillInApi = deleteCalls.length === 0;
    }
    const tabsAfterClose = await page.locator('[data-testid="conversation-tabs"] [role="tab"]').evaluateAll((els) =>
      els.map((el) => ({
        id: el.getAttribute("data-conversation-id"),
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      })),
    );
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForSelector('[data-testid="conversation-tabs"]', { timeout: 15000 });
    await sleep(900);
    const tabsAfterReload = await page.locator('[data-testid="conversation-tabs"] [role="tab"]').evaluateAll((els) =>
      els.map((el) => ({
        id: el.getAttribute("data-conversation-id"),
        text: el.innerText.trim(),
        selected: el.getAttribute("aria-selected") === "true",
      })),
    );
    rec.record("conversation-tabs", "new / switch / close / reload behaviour", {
      tabsBefore,
      tabsAfterNew,
      tabsBeforeSwitch,
      urlAfterNew,
      switchTargetId: switchTarget?.id ?? null,
      selectedAfterSwitch,
      urlAfterSwitch,
      closedViaLocalHideOnly: closedStillInApi,
      closeTargetId: closeTarget?.id ?? null,
      closeWorked,
      tabsAfterClose,
      tabsAfterReload,
      urlAfterReload: page.url(),
    });
  }
  collectErrors("workbench");

  // ---------- Settings / Console / Eval / Connectors / Agents / Skills / Schedules ----------
  const pages = [
    { key: "settings", url: "/settings", selector: '[data-testid="settings-page"]', visual: "05-settings-1440x900.png", ui: "ui-page-settings.png" },
    { key: "console", url: "/settings/console", selector: '[data-testid="console-page"]', visual: "06-console-1440x900.png", ui: "ui-page-console.png" },
    { key: "eval", url: "/settings/eval", selector: '[data-testid="eval-page"]', ui: "ui-page-eval.png" },
    { key: "connectors", url: "/settings/connectors", selector: '[data-testid="connectors-page"]', ui: "ui-page-connectors.png" },
    { key: "agents", url: "/agents", selector: '[data-testid="agents-page"]', ui: "ui-page-agents.png" },
    { key: "skills", url: "/skills", selector: '[data-testid="skills-page"]', ui: "ui-page-skills.png" },
    { key: "schedules", url: "/schedules", selector: '[data-testid="schedules-page"]', ui: "ui-page-schedules.png" },
  ];
  const pageResults = [];
  for (const item of pages) {
    resetErrors();
    await goto(page, item.url, item.selector);
    await sleep(900);
    if (item.visual) await shot(page, VISUAL_DIR, item.visual);
    await shot(page, EVIDENCE_DIR, item.ui);
    const info = await page.evaluate(() => ({
      overflow: document.documentElement.scrollWidth - window.innerWidth,
      h1: document.querySelector("h1")?.innerText?.trim() ?? null,
      text: document.body.innerText.slice(0, 260),
      settingsTabs:
        [...document.querySelectorAll('[aria-label="设置分区"] [role="tab"]')].map((el) => ({
          text: el.innerText.trim(),
          selected: el.getAttribute("aria-selected") === "true",
        })) ?? [],
    }));
    pageResults.push({
      page: item.key,
      url: item.url,
      finalUrl: page.url(),
      ...info,
      errors: {
        consoleErrors: [...logs.consoleErrors],
        pageErrors: [...logs.pageErrors],
        httpErrors: [...logs.httpErrors],
        requestFailures: [...logs.requestFailures],
      },
    });
  }
  rec.record("pages", "opened Settings/Console/Eval/Connectors/Agents/Skills/Schedules", { pages: pageResults });

  // Console Select (filters) geometry: filters live on the Inbox section tab.
  await goto(page, "/settings/console", '[data-testid="console-page"]');
  await sleep(900);
  const inboxTab = page.locator('[aria-label="控制台分区"] [role="tab"]').filter({ hasText: "Inbox" }).first();
  if (await inboxTab.count()) {
    await inboxTab.click();
    await sleep(900);
  }
  const filterSelect = page.locator('[role="combobox"][aria-label="来源筛选"]').first();
  if (await filterSelect.count()) {
    await filterSelect.scrollIntoViewIfNeeded();
    await filterSelect.click();
    await page.waitForSelector('[data-slot="select-content"]', { timeout: 5000 });
    await sleep(200);
    const consoleSelect = await page.evaluate(() => {
      const list = document.querySelector('[data-slot="select-content"]');
      const trigger = document.querySelector('[role="combobox"][aria-label="来源筛选"]');
      const lr = list?.getBoundingClientRect();
      const tr = trigger?.getBoundingClientRect();
      return {
        listRect: lr && { top: Math.round(lr.top), left: Math.round(lr.left), width: Math.round(lr.width), height: Math.round(lr.height) },
        triggerRect: tr && { top: Math.round(tr.top), bottom: Math.round(tr.bottom), left: Math.round(tr.left) },
        gapBelowTrigger: lr && tr ? Math.round(lr.top - tr.bottom) : null,
        dxFromTrigger: lr && tr ? Math.round(lr.left - tr.left) : null,
        options: [...document.querySelectorAll('[data-slot="select-content"] [role="option"]')].map((el) => el.innerText.trim()),
      };
    });
    await shot(page, EVIDENCE_DIR, "ui-select-console-filter.png");
    rec.record("select-console-filter", "console 来源筛选 Select opens anchored below trigger", consoleSelect);
    await page.keyboard.press("Escape");
  }

  // Summary of console errors
  const totalConsoleErrors = Object.values(routeErrors).reduce((sum, r) => sum + r.consoleErrors.length, 0);
  const totalPageErrors = Object.values(routeErrors).reduce((sum, r) => sum + r.pageErrors.length, 0);
  const totalHttpErrors = Object.values(routeErrors).reduce((sum, r) => sum + r.httpErrors.length, 0);
  rec.record("error-totals", "console/page/http errors across all visited pages", {
    totalConsoleErrors,
    totalPageErrors,
    totalHttpErrors,
    routeErrors,
  });

  rec.flush(EVIDENCE_DIR, { finishedAt: new Date().toISOString(), consoleErrors: logs.consoleErrors });
  console.log("VISUAL+UI DONE");
} catch (error) {
  console.error("[w7] FAILED", error);
  try {
    await shot(page, EVIDENCE_DIR, "ui-failure.png");
    fs.writeFileSync(path.join(EVIDENCE_DIR, "ui-failure-body.txt"), await bodyText(page));
  } catch {}
  rec.record("failure", String(error?.stack || error));
  rec.flush(EVIDENCE_DIR, { failed: true, routeErrors });
  process.exitCode = 1;
} finally {
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
}
