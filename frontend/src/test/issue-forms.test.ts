import { describe, expect, it } from "vitest";

import {
  emptyIssueForm,
  emptyProjectForm,
  issueToFormState,
  splitChecklistInput,
  splitTagInput,
  validateIssueCreateForm,
  validateIssuePatchForm,
  validateProjectForm,
} from "@/lib/issue-forms";
import type { Issue } from "@/lib/types";

const BASE_ISSUE: Issue = {
  id: "i_1",
  project_id: "p_1",
  number: 1,
  key: "SA-1",
  title: "预约表单",
  description: "表单校验",
  status: "todo",
  priority: "high",
  assignee_type: "agent",
  assignee_agent_id: "a_nova",
  assignee_agent_key: "nova",
  labels: ["前端", "表单"],
  estimate: 3,
  branch: "feat/booking-form",
  acceptance_checklist: [
    { id: "c1", text: "必填校验", done: true },
    { id: "c2", text: "提交反馈", done: false },
  ],
  depends_on: ["i_0"],
  dependents: [],
  blocked: false,
  blocked_by: [],
};

describe("project form validation (Zod)", () => {
  it("accepts empty optional fields and applies default priority", () => {
    const result = validateProjectForm(emptyProjectForm());
    expect(result).toEqual({ ok: true, data: { priority: "P1" } });
  });

  it("parses tags, priority, name and description", () => {
    const result = validateProjectForm({
      name: "  春山烘焙 · 新品页  ",
      description: " 新品展示与预订 ",
      priority: "P0",
      tagsText: "烘焙，官网, 烘焙，",
    });
    expect(result).toEqual({
      ok: true,
      data: {
        name: "春山烘焙 · 新品页",
        description: "新品展示与预订",
        priority: "P0",
        tags: ["烘焙", "官网"],
      },
    });
  });

  it("rejects over-long names, tags and too many tags", () => {
    const longName = validateProjectForm({ ...emptyProjectForm(), name: "x".repeat(121) });
    expect(longName.ok).toBe(false);
    if (!longName.ok) expect(longName.errors.name).toContain("120");

    const longTag = validateProjectForm({ ...emptyProjectForm(), tagsText: "x".repeat(33) });
    expect(longTag.ok).toBe(false);
    if (!longTag.ok) expect(longTag.errors.tags).toContain("32");

    const many = Array.from({ length: 21 }, (_, index) => `tag${index}`).join(",");
    const tooMany = validateProjectForm({ ...emptyProjectForm(), tagsText: many });
    expect(tooMany.ok).toBe(false);
    if (!tooMany.ok) expect(tooMany.errors.tags).toContain("20");
  });
});

describe("issue form validation (Zod)", () => {
  it("requires a title and assigns defaults when omitted", () => {
    const missing = validateIssueCreateForm(emptyIssueForm());
    expect(missing.ok).toBe(false);
    if (!missing.ok) expect(missing.errors.title).toBe("标题不能为空");

    const whitespace = validateIssueCreateForm({ ...emptyIssueForm(), title: "   " });
    expect(whitespace.ok).toBe(false);

    const valid = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "到店预约表单与校验",
    });
    expect(valid.ok).toBe(true);
    if (valid.ok) {
      expect(valid.data).toMatchObject({
        title: "到店预约表单与校验",
        priority: "medium",
        assignee_type: "none",
        assignee_agent_id: null,
        labels: [],
        estimate: null,
        branch: null,
        depends_on: [],
      });
      expect(valid.data).not.toHaveProperty("status");
    }
  });

  it("requires an agent when assignee_type=agent", () => {
    const missingAgent = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      assigneeType: "agent",
      assigneeAgentId: "",
    });
    expect(missingAgent.ok).toBe(false);
    if (!missingAgent.ok) expect(missingAgent.errors.assignee_agent_id).toContain("Agent");

    const withAgent = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      assigneeType: "agent",
      assigneeAgentId: "a_nova",
    });
    expect(withAgent.ok).toBe(true);
    if (withAgent.ok) {
      expect(withAgent.data.assignee_type).toBe("agent");
      expect(withAgent.data.assignee_agent_id).toBe("a_nova");
    }
  });

  it("validates branch, estimate, labels and checklist", () => {
    const badBranch = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      branch: "Feature/Booking",
    });
    expect(badBranch.ok).toBe(false);
    if (!badBranch.ok) expect(badBranch.errors.branch).toBeTruthy();

    for (const badEstimate of ["-1", "1.5", "abc"]) {
      const result = validateIssueCreateForm({
        ...emptyIssueForm(),
        title: "任务",
        estimateText: badEstimate,
      });
      expect(result.ok).toBe(false);
      if (!result.ok) expect(result.errors.estimate).toBeTruthy();
    }

    const tooManyLabels = Array.from({ length: 21 }, (_, index) => `l${index}`).join(",");
    const labels = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      labelsText: tooManyLabels,
    });
    expect(labels.ok).toBe(false);
    if (!labels.ok) expect(labels.errors.labels).toContain("20");

    const tooManyChecklist = Array.from({ length: 51 }, (_, index) => `item ${index}`).join("\n");
    const checklist = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      checklistText: tooManyChecklist,
    });
    expect(checklist.ok).toBe(false);
    if (!checklist.ok) expect(checklist.errors.acceptance_checklist).toContain("50");

    const longItem = validateIssueCreateForm({
      ...emptyIssueForm(),
      title: "任务",
      checklistText: "x".repeat(501),
    });
    expect(longItem.ok).toBe(false);
    if (!longItem.ok) expect(longItem.errors.acceptance_checklist).toContain("500");
  });

  it("builds a complete create body and a patch body with status", () => {
    const form = {
      ...emptyIssueForm(),
      title: "  预约表单  ",
      description: "字段与校验",
      priority: "high" as const,
      assigneeType: "agent" as const,
      assigneeAgentId: "a_nova",
      labelsText: "前端，表单, 前端",
      estimateText: "3",
      branch: " feat/booking-form ",
      dependsOn: ["i_0"],
      checklistText: "必填校验\n提交反馈\n",
    };
    const created = validateIssueCreateForm(form);
    expect(created.ok).toBe(true);
    if (created.ok) {
      expect(created.data).toEqual({
        title: "预约表单",
        description: "字段与校验",
        priority: "high",
        assignee_type: "agent",
        assignee_agent_id: "a_nova",
        labels: ["前端", "表单"],
        estimate: 3,
        branch: "feat/booking-form",
        depends_on: ["i_0"],
        acceptance_checklist: [
          { text: "必填校验", done: false },
          { text: "提交反馈", done: false },
        ],
      });
    }

    const patched = validateIssuePatchForm({ ...form, status: "in_review" });
    expect(patched.ok).toBe(true);
    if (patched.ok) expect(patched.data.status).toBe("in_review");
  });

  it("round-trips an existing Issue through drawer state, preserving checklist ids", () => {
    const state = issueToFormState(BASE_ISSUE);
    expect(state.assigneeType).toBe("agent");
    expect(state.assigneeAgentId).toBe("a_nova");
    expect(state.estimateText).toBe("3");
    expect(state.checklist).toEqual(BASE_ISSUE.acceptance_checklist);

    const patched = validateIssuePatchForm({
      ...state,
      title: "预约表单 v2",
      status: "in_progress",
      checklist: state.checklist?.map((item, index) =>
        index === 0 ? { ...item, done: false } : item,
      ),
    });
    expect(patched.ok).toBe(true);
    if (patched.ok) {
      expect(patched.data.title).toBe("预约表单 v2");
      expect(patched.data.acceptance_checklist).toEqual([
        { id: "c1", text: "必填校验", done: false },
        { id: "c2", text: "提交反馈", done: false },
      ]);
    }
  });

  it("splits tag and checklist text inputs", () => {
    expect(splitTagInput(" a，b , c\n a ")).toEqual(["a", "b", "c"]);
    expect(splitChecklistInput("第一条\n\n 第二条 ")).toEqual([
      { text: "第一条", done: false },
      { text: "第二条", done: false },
    ]);
  });
});
