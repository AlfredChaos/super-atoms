---
name: atomsdb-client
description: "在 Super Atoms 生成的前端应用里使用同源 atomsdb SDK（window.atomsdb）持久化浏览器数据：读写 key、批量事务、前缀列表与错误处理。"
category: frontend
license: MIT
---

# atomsdb Client

Super Atoms 发布的应用是纯静态前端（无业务后端、无 SQL）。需要刷新后仍保留的数据，一律通过应用同源的 `/sdk.js` 提供的 `window.atomsdb` 写入平台键值存储。

## 何时使用

- 待办、预约、设置等需要「刷新页面/重新打开仍在」的浏览器数据。
- 需要一次原子写入多个 key（例如表单草稿 + 计数）时用 `atomsdb.batch`。
- 不要用内存变量、静态 HTML 预填值或 `localStorage` 冒充持久化；`localStorage` 只由 SDK 用来保存匿名 `client_id`。

## 必须遵守的边界

1. 页面必须加载同源脚本 `<script src="/sdk.js"></script>`（starter 模板已注入），并在业务代码之前执行。
2. 所有 `atomsdb.*` 调用返回 Promise；启动时先读取再渲染，写操作成功后更新 UI。
3. 数据按 `(namespace, client_id)` 隔离：预览 `pv-*` 与发布 `<slug>` 是不同 origin，各自独立 `client_id` 与数据；跨设备/跨用户不共享。
4. `client_id` 只是匿名分区标识，**不是认证或密钥**；不要把它当共享空间口令，也不要展示给用户当账号。
5. 限制：单个 `value` 序列化后 ≤ 64KB；每个 `(namespace, client_id)` 最多 256 个 key；`batch` 最多 50 个操作（单事务，任一失败整体回滚）。key 必须匹配 `^[A-Za-z0-9._:-]{1,128}$`。
6. SDK 失败会抛 `Error`（带 `error.code` / `status`，也可读 `atomsdb.lastError`）；必须显示可读的错误状态，不得静默吞掉或伪装保存成功。

## API 速查

所有方法均返回 Promise；`client_id` 由 SDK 自动管理（`localStorage["atomsdb:client_id"]`）。

| 调用 | 行为 |
|---|---|
| `atomsdb.get(key)` | 读取一个 key；不存在返回 `null` |
| `atomsdb.set(key, value)` | 写入/覆盖 key（value 为任意 JSON） |
| `atomsdb.remove(key)` | 删除 key；返回 boolean |
| `atomsdb.list(prefix = "")` | 按 key 前缀列出；返回 `[{key, value}]` |
| `atomsdb.batch(operations)` | 原子批量操作：`[{op: "put", key, value} \| {op: "delete", key}]` |
| `atomsdb.clientId` | 当前 origin 的匿名 client_id（只读） |

## 示例：刷新后仍在的待办清单

```html
<script src="/sdk.js"></script>
<ul id="todos"></ul>
<input id="text" placeholder="下一步做什么" />
<button id="add">添加</button>
<p id="error" role="alert" hidden></p>

<script>
  const listEl = document.getElementById("todos");
  const errorEl = document.getElementById("error");

  function showError(cause) {
    errorEl.hidden = false;
    errorEl.textContent = `保存失败：${cause?.message ?? "未知错误"}（${cause?.code ?? "unknown"}）`;
  }

  async function render() {
    const rows = await window.atomsdb.list("todo:");
    listEl.replaceChildren(
      ...rows.map(({ key, value }) => {
        const li = document.createElement("li");
        li.textContent = value.text;
        const done = document.createElement("input");
        done.type = "checkbox";
        done.checked = Boolean(value.done);
        done.addEventListener("change", async () => {
          try {
            await window.atomsdb.set(key, { ...value, done: done.checked });
            errorEl.hidden = true;
          } catch (cause) {
            showError(cause);
          }
        });
        li.prepend(done);
        return li;
      }),
    );
  }

  document.getElementById("add").addEventListener("click", async () => {
    const input = document.getElementById("text");
    const text = input.value.trim();
    if (!text) return;
    const key = `todo:${Date.now().toString(36)}`;
    try {
      await window.atomsdb.set(key, { text, done: false });
      input.value = "";
      errorEl.hidden = true;
      await render();
    } catch (cause) {
      showError(cause);
    }
  });

  render().catch(showError);
</script>
```

## 示例：原子批量写入（预约表单）

```js
async function submitBooking(form) {
  const last = {
    name: form.name.value,
    phone: form.phone.value,
    time: form.time.value,
  };
  const previous = (await window.atomsdb.get("booking:count")) ?? { count: 0 };
  await window.atomsdb.batch([
    { op: "put", key: "booking:last", value: last },
    { op: "put", key: "booking:count", value: { count: previous.count + 1 } },
  ]);
}
```

## 自检清单

- [ ] 业务脚本前已加载 `/sdk.js`
- [ ] 启动时从 atomsdb 读取并渲染，而不是写死示例数据
- [ ] 每次用户写入后刷新页面，数据仍在
- [ ] 捕获错误并展示可见提示
- [ ] key 带业务前缀（如 `todo:`、`booking:`），避免超过 256 个 key

完整 HTTP 语义与错误码见 `references/api-reference.md`。
