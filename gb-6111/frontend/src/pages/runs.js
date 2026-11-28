import { api } from "../api/workbench.js";
import { empty, pageHeading, section } from "../components/common/panel.js";
import { status } from "../components/common/status.js";
import { table } from "../components/common/table.js";
import { poll } from "../hooks/poll.js";
import { el } from "../utils/dom.js";
import { bytes, time } from "../utils/format.js";

const WAITING = new Set(["queued", "running"]);

function repositoryMeter(repository) {
  if (!repository) return null;
  const ratio = repository.capacity ? Math.min(repository.occupied / repository.capacity, 1) : 0;
  return el("div", {class: "repository", "data-testid": "repository"},
    el("span", {}, "库房占用"),
    el("strong", {}, `${bytes(repository.occupied)} / ${bytes(repository.capacity)}`),
    el("span", {class: "meter", role: "img", "aria-label": `已占用 ${Math.round(ratio * 100)}%`},
      el("span", {style: `width:${(ratio * 100).toFixed(1)}%`})),
    el("span", {class: "empty"}, `可用 ${bytes(repository.free)}`));
}

function reportState(run) {
  const reason = run.status === "failed" ? run.failure : run.result?.summary;
  return el("div", {class: "stack", id: "run-state"}, status(run.status),
    el("p", {}, WAITING.has(run.status) ? "后台正在按库房容量排队调度，页面会自动更新。" : reason),
    run.wait_reason ? el("p", {class: "empty"}, `等待原因：${run.wait_reason}`) : null,
    run.archive_bytes != null ? el("p", {class: "empty"}, `本卷归档占用：${bytes(run.archive_bytes)}`) : null,
    run.status === "done" ? el("a", {class: "button", href: `#evidence/${run.id}`}, "查看业务证据") : null);
}

export async function runsPage(config, route, signal) {
  const [items, repository] = await Promise.all([api.runs(), api.repository(signal)]);
  const latest = route.id ? await api.run(route.id, signal) : items[0];
  const detail = latest ? reportState(latest) : empty("进入资料页，选用一个业务样本并提交执行。");
  async function refresh() {
    try {
      const [next, nextRepository] = await Promise.all([api.run(latest.id, signal), api.repository(signal)]);
      if (!signal.aborted) {
        detail.replaceChildren(...reportState(next).childNodes);
        const meter = document.querySelector('[data-testid="repository"]');
        if (meter) meter.replaceWith(repositoryMeter(nextRepository));
        const badge = document.querySelector(`[data-run="${next.id}"] .status`);
        if (badge) badge.replaceWith(status(next.status));
      }
      return WAITING.has(next.status);
    } catch (error) {
      if (!signal.aborted) detail.append(el("p", {role: "alert"}, error.message));
      return false;
    }
  }
  if (latest && WAITING.has(latest.status)) poll(refresh, signal);
  return el("div", {class: "page"},
    pageHeading(config.modules[2], config.parameter_label),
    repositoryMeter(repository),
    latest ? section(latest.case_title, detail) : detail,
    section("执行批次", items.length ? table(
      ["资料", "编号", "参数", "归档占用", "状态", "等待原因", "提交时间"],
      items.map(run => [
        el("a", {"data-run": run.id, href: `#runs/${run.id}`}, run.case_title),
        run.id,
        run.parameter,
        run.archive_bytes != null ? bytes(run.archive_bytes) : "—",
        el("span", {"data-run": run.id}, status(run.status)),
        run.wait_reason || "—",
        time(run.created_at),
      ]), "执行批次") : empty("暂无执行记录。")));
}
