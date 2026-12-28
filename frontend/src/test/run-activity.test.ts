import { describe, expect, it } from "vitest";

import {
  activityGroupKey,
  groupRunSteps,
  humanizeRunStep,
  isActiveRunStep,
  stepPhase,
  terminalTicketPhase,
  type RunStepLike,
} from "@/lib/run-activity";

function step(overrides: Partial<RunStepLike> & { key: string }): RunStepLike {
  return {
    ticket_id: "t_1",
    assignment_id: "a_1",
    agent_key: "nova",
    step_index: 0,
    title: "步骤",
    status: "working",
    detail: null,
    started_at: 1_700_000_000_000,
    updated_at: 1_700_000_000_000,
    finished_at: null,
    ...overrides,
  };
}

describe("humanizeRunStep", () => {
  it("maps file tools to human titles with the path as a tool pill", () => {
    expect(humanizeRunStep("file_write", "src/App.tsx")).toEqual({
      title: "写入文件",
      pillLabel: "写入",
      pillValue: "src/App.tsx",
    });
    expect(humanizeRunStep("file_read", "README.md")).toEqual({
      title: "读取文件",
      pillLabel: "读取",
      pillValue: "README.md",
    });
    expect(humanizeRunStep("file_list", "src/components")).toEqual({
      title: "浏览文件",
      pillLabel: "浏览",
      pillValue: "src/components",
    });
    expect(humanizeRunStep("file_delete", "old.css")).toEqual({
      title: "删除文件",
      pillLabel: "删除",
      pillValue: "old.css",
    });
    expect(humanizeRunStep("edit_file", "theme.css")).toMatchObject({
      title: "更新文件",
      pillLabel: "更新",
      pillValue: "theme.css",
    });
  });

  it("maps prefixed raw tool step titles from run.step events", () => {
    expect(humanizeRunStep("完成工具 file_write", null)).toEqual({
      title: "写入文件",
      pillLabel: "写入",
      pillValue: null,
    });
    expect(humanizeRunStep("调用工具 file_read", "README.md")).toEqual({
      title: "读取文件",
      pillLabel: "读取",
      pillValue: "README.md",
    });
  });

  it("maps Milo system tool step titles to Chinese labels", () => {
    expect(humanizeRunStep("完成工具 create_project", null)).toMatchObject({
      title: "创建项目",
    });
    expect(humanizeRunStep("调用工具 create_issue", null)).toMatchObject({
      title: "创建 Issue",
    });
    expect(humanizeRunStep("完成工具 add_issue_dependency", null)).toMatchObject({
      title: "添加依赖",
    });
    expect(humanizeRunStep("完成工具 create_schedule", null)).toMatchObject({
      title: "创建定时任务",
    });
  });

  it("parses tool JSON titles and omits raw JSON/file contents from detail", () => {
    const titleJson = JSON.stringify({ tool: "file_write", args: { path: "src/App.tsx" } });
    expect(humanizeRunStep(titleJson, JSON.stringify({ content: "SECRET".repeat(100) }))).toEqual({
      title: "写入文件",
      pillLabel: "写入",
      pillValue: "src/App.tsx",
    });

    const detailJson = JSON.stringify({
      path: "src/BookingForm.tsx",
      content: "line 1\nline 2\nlong file body".repeat(20),
    });
    const human = humanizeRunStep("file_write", detailJson);
    expect(human.title).toBe("写入文件");
    expect(human.pillValue).toBe("src/BookingForm.tsx");
    expect(JSON.stringify(human)).not.toContain("line 1");
    expect(JSON.stringify(human)).not.toContain("content");

    expect(humanizeRunStep("file_read", JSON.stringify({ content: "raw output" }))).toEqual({
      title: "读取文件",
      pillLabel: "读取",
      pillValue: null,
    });
  });

  it("keeps human pipeline titles, short details and rejects long/multiline/JSON noise", () => {
    expect(humanizeRunStep("构建版本", "vite build")).toEqual({
      title: "构建版本",
      pillLabel: "命令",
      pillValue: "vite build",
    });
    expect(humanizeRunStep("验收检查", "5/5 通过")).toMatchObject({
      title: "验收检查",
      pillLabel: "说明",
      pillValue: "5/5 通过",
    });
    const longDetail = humanizeRunStep("读取模板", "x".repeat(500));
    expect(longDetail.pillValue).toBeNull();
    const multiline = humanizeRunStep("读取文件", "line one\nline two");
    expect(multiline.pillValue).toBeNull();
    expect(humanizeRunStep("{not-json", '{"secret":true}')).toEqual({
      title: "执行步骤",
      pillLabel: null,
      pillValue: null,
    });
    expect(humanizeRunStep("unknown_snake_tool", null).title).toBe("执行步骤");
    expect(humanizeRunStep("写入" + "很长的标题".repeat(40), null).title.length).toBeLessThanOrEqual(80);
  });
});

describe("groupRunSteps", () => {
  const base = 1_700_000_000_000;

  it("groups by ticket/assignment/agent, sorts steps and marks active/failed/done", () => {
    const groups = groupRunSteps([
      step({ key: "s1", ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 1, status: "done", started_at: base + 1000, finished_at: base + 1500 }),
      step({ key: "s0", ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova", step_index: 0, status: "done", started_at: base, finished_at: base + 500 }),
      step({ key: "s2", ticket_id: "t_2", assignment_id: "a_2", agent_key: "milo", step_index: 0, status: "working", started_at: base + 2000 }),
      step({ key: "s3", ticket_id: "t_3", assignment_id: "a_3", agent_key: "pip", step_index: 0, status: "failed", started_at: base + 3000, finished_at: base + 3100 }),
    ]);

    expect(groups.map((group) => group.key)).toEqual([
      activityGroupKey({ ticket_id: "t_1", assignment_id: "a_1", agent_key: "nova" }),
      activityGroupKey({ ticket_id: "t_2", assignment_id: "a_2", agent_key: "milo" }),
      activityGroupKey({ ticket_id: "t_3", assignment_id: "a_3", agent_key: "pip" }),
    ]);
    expect(groups[0].status).toBe("done");
    expect(groups[0].steps.map((item) => item.number)).toEqual([1, 2]);
    expect(groups[0].finishedAt).toBe(base + 1500);
    expect(groups[1].status).toBe("working");
    expect(groups[1].finishedAt).toBeNull();
    expect(groups[2].status).toBe("failed");
  });

  it("keeps separate ticketless Milo runs as distinct activity groups", () => {
    const groups = groupRunSteps([
      step({
        key: "m1",
        ticket_id: null,
        assignment_id: null,
        agent_key: "milo",
        run_id: "r1",
        step_index: 0,
        status: "done",
        started_at: base,
        finished_at: base + 100,
      }),
      step({
        key: "m2",
        ticket_id: null,
        assignment_id: null,
        agent_key: "milo",
        run_id: "r2",
        step_index: 0,
        status: "done",
        started_at: base + 1000,
        finished_at: base + 1100,
      }),
    ]);
    expect(groups).toHaveLength(2);
    expect(groups.map((group) => group.steps[0]?.key)).toEqual(["m1", "m2"]);
  });

  it("classifies step phases", () => {
    expect(stepPhase("working")).toBe("working");
    expect(stepPhase("running")).toBe("working");
    expect(stepPhase("done")).toBe("done");
    expect(stepPhase("completed")).toBe("done");
    expect(stepPhase("failed")).toBe("failed");
    expect(stepPhase("error")).toBe("failed");
    expect(stepPhase("queued")).toBe("pending");
  });

  it("keeps steps from different rounds and agents distinct in chronological order", () => {
    const groups = groupRunSteps([
      step({ key: "n2a", run_id: "r2", round_index: 1, step_index: 1, started_at: base + 2000, status: "done" }),
      step({ key: "n1a", run_id: "r1", round_index: 0, step_index: 1, started_at: base, status: "done" }),
      step({ key: "n1b", run_id: "r1", round_index: 0, step_index: 2, started_at: base + 100, status: "done" }),
      step({ key: "p1a", agent_key: "pip", run_id: "pr1", round_index: 0, step_index: 1, started_at: base + 50, status: "done" }),
    ]);
    expect(groups).toHaveLength(2);
    expect(groups[0].steps.map((item) => item.key)).toEqual(["n1a", "n1b", "n2a"]);
    expect(groups[1].steps.map((item) => item.key)).toEqual(["p1a"]);
  });

  it("does not stay running for terminal tickets with orphan working rows", () => {
    const tickets = {
      t_fail: { stage: "failed", outcome: "failed" },
      t_done: { stage: "done", outcome: "delivered" },
      t_working: { stage: "working", outcome: null },
    };
    const orphanFail = step({ key: "f1", ticket_id: "t_fail", agent_key: "pip", status: "working" });
    const orphanDone = step({ key: "d1", ticket_id: "t_done", agent_key: "nova", status: "working" });
    const stillRunning = step({ key: "w1", ticket_id: "t_working", agent_key: "nova", status: "working" });

    expect(terminalTicketPhase({ stage: "working" })).toBeNull();
    expect(terminalTicketPhase({ stage: "done", outcome: "stopped" })).toBe("failed");
    expect(isActiveRunStep(orphanFail, tickets)).toBe(false);
    expect(isActiveRunStep(stillRunning, tickets)).toBe(true);

    const groups = groupRunSteps([orphanFail, orphanDone, stillRunning], tickets);
    const byTicket = Object.fromEntries(groups.map((group) => [group.ticketId, group]));
    expect(byTicket.t_fail.status).toBe("failed");
    expect(byTicket.t_fail.steps[0].phase).toBe("failed");
    expect(byTicket.t_done.status).toBe("done");
    expect(byTicket.t_done.steps[0].phase).toBe("done");
    expect(byTicket.t_working.status).toBe("working");
    expect(byTicket.t_working.steps[0].phase).toBe("working");
  });

  it("keeps historical failed rounds visible without failing a completed final round", () => {
    const steps = [
      step({ key: "p0a", agent_key: "pip", round_index: 0, step_index: 0, status: "failed", started_at: base, finished_at: base + 100 }),
      step({ key: "p0b", agent_key: "pip", round_index: 0, step_index: 1, status: "failed", started_at: base + 50, finished_at: base + 100 }),
      step({ key: "p1a", agent_key: "pip", round_index: 1, step_index: 0, status: "done", started_at: base + 200, finished_at: base + 300 }),
      step({ key: "p1b", agent_key: "pip", round_index: 1, step_index: 1, status: "done", started_at: base + 250, finished_at: base + 300 }),
    ];

    const [withoutTicket] = groupRunSteps(steps);
    expect(withoutTicket.status).toBe("done");
    expect(withoutTicket.steps.map((item) => item.phase)).toEqual(["failed", "failed", "done", "done"]);

    const [withTicket] = groupRunSteps(steps, { t_1: { stage: "done", outcome: "delivered" } });
    expect(withTicket.status).toBe("done");
  });

  it("keeps an all-done group working while the ticket or conversation run is active", () => {
    const steps = [
      step({ key: "n0", agent_key: "nova", round_index: 0, step_index: 0, status: "done", started_at: base, finished_at: base + 100 }),
      step({ key: "n1", agent_key: "nova", round_index: 1, step_index: 0, status: "done", started_at: base + 200, finished_at: base + 300 }),
    ];

    const [ticketWorking] = groupRunSteps(steps, { t_1: { stage: "working", outcome: null } });
    expect(ticketWorking.status).toBe("working");
    expect(ticketWorking.finishedAt).toBeNull();

    const [conversationActive] = groupRunSteps(steps, undefined, { runActive: true });
    expect(conversationActive.status).toBe("working");
    expect(conversationActive.finishedAt).toBeNull();

    const [conversationIdle] = groupRunSteps(steps, undefined, { runActive: false });
    expect(conversationIdle.status).toBe("done");
  });

  it("only marks failed from the terminal ticket state or a failed final round", () => {
    const mixedRounds = [
      step({ key: "f0", round_index: 0, step_index: 0, status: "failed", started_at: base, finished_at: base + 100 }),
      step({ key: "f1", round_index: 1, step_index: 0, status: "done", started_at: base + 200, finished_at: base + 300 }),
    ];
    const [terminalFailed] = groupRunSteps(mixedRounds, { t_1: { stage: "failed", outcome: "failed" } });
    expect(terminalFailed.status).toBe("failed");

    const [finalRoundFailed] = groupRunSteps([
      step({ key: "g0", round_index: 0, step_index: 0, status: "done", started_at: base, finished_at: base + 100 }),
      step({ key: "g1", round_index: 1, step_index: 0, status: "failed", started_at: base + 200, finished_at: base + 300 }),
    ]);
    expect(finalRoundFailed.status).toBe("failed");
  });

  it("does not revive older tickets when a newer conversation run is active", () => {
    const groups = groupRunSteps(
      [
        step({ key: "old", ticket_id: "t_old", agent_key: "pip", status: "done", started_at: base, finished_at: base + 100 }),
        step({ key: "new", ticket_id: "t_new", agent_key: "nova", status: "done", started_at: base + 1000, finished_at: base + 1100 }),
      ],
      undefined,
      { runActive: true },
    );
    const byTicket = Object.fromEntries(groups.map((group) => [group.ticketId, group]));
    expect(byTicket.t_old.status).toBe("done");
    expect(byTicket.t_new.status).toBe("working");
  });
});
