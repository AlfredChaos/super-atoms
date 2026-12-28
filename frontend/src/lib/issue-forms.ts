import { z } from "zod";

import type {
  CreateProjectBody,
  Issue,
  IssueAssigneeType,
  IssueCreateBody,
  IssuePatchBody,
  IssuePriority,
  IssueStatus,
  ProjectPriority,
} from "@/lib/types";

export const ISSUE_BRANCH_RE = /^[a-z0-9][a-z0-9._/-]{0,63}$/;

export const PROJECT_PRIORITY_VALUES = ["P0", "P1", "P2", "P3"] as const;
export const ISSUE_PRIORITY_VALUES = ["low", "medium", "high"] as const;
export const ISSUE_STATUS_VALUES = ["todo", "in_progress", "in_review", "done"] as const;
export const ISSUE_ASSIGNEE_TYPE_VALUES = ["none", "owner", "agent"] as const;

export type FormErrors = Record<string, string>;

export type FormResult<T> =
  | { ok: true; data: T }
  | { ok: false; errors: FormErrors };

function firstErrors(error: z.ZodError): FormErrors {
  const errors: FormErrors = {};
  for (const issue of error.issues) {
    const key = issue.path.length > 0 ? String(issue.path[0]) : "_form";
    if (!errors[key]) errors[key] = issue.message;
  }
  return errors;
}

/** Split comma / Chinese-comma / newline separated tags into trimmed unique values. */
export function splitTagInput(text: string): string[] {
  const seen = new Set<string>();
  const tags: string[] = [];
  for (const raw of text.split(/[,，\n]/)) {
    const value = raw.trim();
    if (!value || seen.has(value)) continue;
    seen.add(value);
    tags.push(value);
  }
  return tags;
}

/** Split a checklist textarea (one item per line) into unchecked checklist items. */
export function splitChecklistInput(text: string): Array<{ text: string; done: boolean }> {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0)
    .map((line) => ({ text: line, done: false }));
}

/* ------------------------------------------------------------------ */
/* Projects                                                            */
/* ------------------------------------------------------------------ */

const tagSchema = z.string().trim().min(1, "标签不能为空").max(32, "单个标签最多 32 字符");

export const projectFormSchema = z.object({
  name: z.string().trim().max(120, "项目名称最多 120 字符"),
  description: z.string().trim().max(2000, "项目简介最多 2000 字符"),
  priority: z.enum(PROJECT_PRIORITY_VALUES),
  tags: z.array(tagSchema).max(20, "最多 20 个标签"),
});

export interface ProjectFormState {
  name: string;
  description: string;
  priority: string;
  tagsText: string;
}

export function emptyProjectForm(): ProjectFormState {
  return { name: "", description: "", priority: "P1", tagsText: "" };
}

export function validateProjectForm(state: ProjectFormState): FormResult<CreateProjectBody> {
  const parsed = projectFormSchema.safeParse({
    name: state.name,
    description: state.description,
    priority: state.priority,
    tags: splitTagInput(state.tagsText),
  });
  if (!parsed.success) return { ok: false, errors: firstErrors(parsed.error) };
  const body: CreateProjectBody = { priority: parsed.data.priority as ProjectPriority };
  if (parsed.data.name) body.name = parsed.data.name;
  if (parsed.data.description) body.description = parsed.data.description;
  if (parsed.data.tags.length > 0) body.tags = parsed.data.tags;
  return { ok: true, data: body };
}

/* ------------------------------------------------------------------ */
/* Issues                                                              */
/* ------------------------------------------------------------------ */

const checklistItemSchema = z.object({
  id: z.string().optional(),
  text: z.string().trim().min(1, "验收项不能为空").max(500, "单条验收项最多 500 字符"),
  done: z.boolean().optional(),
});

export const issueFormSchema = z
  .object({
    title: z.string().trim().min(1, "标题不能为空").max(200, "标题最多 200 字符"),
    description: z.string().trim().max(20000, "描述最多 20000 字符"),
    status: z.enum(ISSUE_STATUS_VALUES),
    priority: z.enum(ISSUE_PRIORITY_VALUES),
    assignee_type: z.enum(ISSUE_ASSIGNEE_TYPE_VALUES),
    assignee_agent_id: z.string().nullable(),
    labels: z.array(tagSchema).max(20, "最多 20 个标签"),
    estimate: z
      .number()
      .int("工作量必须是整数")
      .min(0, "工作量在 0–1000 之间")
      .max(1000, "工作量在 0–1000 之间")
      .nullable(),
    branch: z
      .string()
      .max(64, "分支最多 64 字符")
      .regex(ISSUE_BRANCH_RE, "分支格式不合法：小写字母/数字开头，仅含小写字母、数字、._/-")
      .nullable(),
    depends_on: z.array(z.string()),
    acceptance_checklist: z.array(checklistItemSchema).max(50, "最多 50 条验收项"),
  })
  .superRefine((value, ctx) => {
    if (value.assignee_type === "agent" && !value.assignee_agent_id) {
      ctx.addIssue({
        code: "custom",
        path: ["assignee_agent_id"],
        message: "指派给 Agent 时必须选择 Agent",
      });
    }
  });

export interface IssueFormState {
  title: string;
  description: string;
  status: IssueStatus;
  priority: IssuePriority;
  assigneeType: IssueAssigneeType;
  assigneeAgentId: string;
  labelsText: string;
  estimateText: string;
  branch: string;
  dependsOn: string[];
  checklistText: string;
  checklist?: Array<{ id?: string; text: string; done: boolean }>;
}

export function emptyIssueForm(): IssueFormState {
  return {
    title: "",
    description: "",
    status: "todo",
    priority: "medium",
    assigneeType: "none",
    assigneeAgentId: "",
    labelsText: "",
    estimateText: "",
    branch: "",
    dependsOn: [],
    checklistText: "",
  };
}

export function issueToFormState(issue: Issue): IssueFormState {
  return {
    title: issue.title,
    description: issue.description ?? "",
    status: issue.status,
    priority: issue.priority,
    assigneeType: issue.assignee_type,
    assigneeAgentId: issue.assignee_agent_id ?? "",
    labelsText: issue.labels.join("，"),
    estimateText: issue.estimate === null || issue.estimate === undefined ? "" : String(issue.estimate),
    branch: issue.branch ?? "",
    dependsOn: [...issue.depends_on],
    checklistText: "",
    checklist: (issue.acceptance_checklist ?? []).map((item) => ({
      id: item.id,
      text: item.text,
      done: Boolean(item.done),
    })),
  };
}

/** Parse the estimate text field; empty means "no estimate" (null). */
function parseEstimateText(text: string): { ok: true; value: number | null } | { ok: false; message: string } {
  const trimmed = text.trim();
  if (!trimmed) return { ok: true, value: null };
  if (!/^\d+$/.test(trimmed)) return { ok: false, message: "工作量必须是非负整数" };
  const value = Number(trimmed);
  if (!Number.isSafeInteger(value)) return { ok: false, message: "工作量必须是非负整数" };
  return { ok: true, value };
}

interface ValidatedIssueFields {
  title: string;
  description: string;
  status: IssueStatus;
  priority: IssuePriority;
  assignee_type: IssueAssigneeType;
  assignee_agent_id: string | null;
  labels: string[];
  estimate: number | null;
  branch: string | null;
  depends_on: string[];
  acceptance_checklist: Array<{ id?: string; text: string; done: boolean }>;
}

function validateIssueState(
  state: IssueFormState,
  includeStatus: boolean,
): FormResult<ValidatedIssueFields> {
  const estimate = parseEstimateText(state.estimateText);
  if (!estimate.ok) return { ok: false, errors: { estimate: estimate.message } };

  const branch = state.branch.trim();
  const checklist =
    state.checklist ??
    splitChecklistInput(state.checklistText).map((item) => ({ text: item.text, done: item.done }));

  const parsed = issueFormSchema.safeParse({
    title: state.title,
    description: state.description,
    status: state.status,
    priority: state.priority,
    assignee_type: state.assigneeType,
    assignee_agent_id: state.assigneeType === "agent" ? state.assigneeAgentId || null : null,
    labels: splitTagInput(state.labelsText),
    estimate: estimate.value,
    branch: branch ? branch : null,
    depends_on: state.dependsOn,
    acceptance_checklist: checklist,
  });
  if (!parsed.success) return { ok: false, errors: firstErrors(parsed.error) };

  const data = parsed.data;
  const fields: ValidatedIssueFields = {
    title: data.title,
    description: data.description,
    status: includeStatus ? data.status : "todo",
    priority: data.priority,
    assignee_type: data.assignee_type,
    assignee_agent_id: data.assignee_type === "agent" ? data.assignee_agent_id : null,
    labels: data.labels,
    estimate: data.estimate,
    branch: data.branch,
    depends_on: data.depends_on,
    acceptance_checklist: data.acceptance_checklist.map((item) => ({
      ...(item.id ? { id: item.id } : {}),
      text: item.text,
      done: Boolean(item.done),
    })),
  };
  return { ok: true, data: fields };
}

export function validateIssueCreateForm(state: IssueFormState): FormResult<IssueCreateBody> {
  const result = validateIssueState(state, false);
  if (!result.ok) return result;
  return {
    ok: true,
    data: {
      title: result.data.title,
      description: result.data.description,
      priority: result.data.priority,
      assignee_type: result.data.assignee_type,
      assignee_agent_id: result.data.assignee_agent_id,
      labels: result.data.labels,
      estimate: result.data.estimate,
      branch: result.data.branch,
      depends_on: result.data.depends_on,
      acceptance_checklist: result.data.acceptance_checklist,
    },
  };
}

export function validateIssuePatchForm(state: IssueFormState): FormResult<IssuePatchBody> {
  const result = validateIssueState(state, true);
  if (!result.ok) return result;
  return { ok: true, data: result.data };
}
