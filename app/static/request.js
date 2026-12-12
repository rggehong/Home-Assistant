/* Shared by Web and H5. Keep the deadline active while reading the body too. */
async function homeRequest(path, options = {}, read = (response) => response.json()) {
  const { timeoutMs, signal, ...requestOptions } = options;
  const method = (requestOptions.method || "GET").toUpperCase();
  const controller = new AbortController();
  const abort = () => controller.abort(signal.reason);
  if (signal?.aborted) abort();
  else signal?.addEventListener("abort", abort, { once: true });
  // Device commands (notably standby TV launch) may legitimately take longer.
  const deadline = timeoutMs ?? (method === "GET" ? 30_000 : 120_000);
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, deadline);
  try {
    const response = await fetch(path, {
      credentials: "same-origin", cache: "no-store", ...requestOptions,
      signal: controller.signal,
    });
    return await read(response);
  } catch (error) {
    if (timedOut) {
      throw new Error(method === "GET"
        ? "连接超时，请检查网络后刷新"
        : "响应超时，请刷新确认设备状态后再操作");
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}

// Bind adjustments to the device at input time. A power-off supersedes any
// unsent adjustments and must follow (not race) a write already in flight.
function createClimateCommands(write) {
  const timers = new Map();
  const queues = new Map();
  let revision = 0;

  function cancelTemperature(id) {
    clearTimeout(timers.get(id));
    timers.delete(id);
  }

  async function send(id, payload) {
    if (payload.power === false) cancelTemperature(id);
    const pending = queues.get(id);
    if (pending) {
      if (payload.power === false) pending.length = 0;
      if (payload.target_temperature != null && pending[pending.length - 1]?.target_temperature != null) {
        pending.pop();
      }
      pending.push(payload);
      return;
    }
    const queue = [payload];
    queues.set(id, queue);
    try {
      while (queue.length) await write(id, queue.shift());
    } finally {
      queues.delete(id);
      revision++;
    }
  }

  function schedule(id, payload, delay) {
    cancelTemperature(id);
    const timer = setTimeout(() => {
      if (timers.get(id) !== timer) return;
      timers.delete(id);
      send(id, payload);
    }, delay);
    timers.set(id, timer);
  }

  return {
    send, schedule, cancelTemperature,
    hasNext: (id) => timers.has(id) || Boolean(queues.get(id)?.length),
    adjusting: (id) => timers.has(id) || queues.get(id)?.some((item) => item.target_temperature != null),
    // Never overwrite a write with a stale status read that overlapped it.
    get revision() { return revision; },
    canApplyRefresh: (start) => start === revision && !queues.size,
  };
}

// The Sony power API and the ADB foreground API have independent availability.
// Keep checking power even when wireless debugging is unavailable.
function createTVRefresh(model, { visible, read, label, render, renderApps }) {
  let revision = 0;
  let writing = false;
  let pending = null;
  let nextRead = 0;
  let failures = 0;

  function active(tv) {
    return Boolean(tv?.configured && tv.online && tv.power);
  }

  function suspend() {
    pending?.controller.abort();
    pending = null;
  }

  function display(app) {
    model.tvForeground = app;
    label.removeAttribute("title");
    if (!active(model.tv)) label.textContent = model.tv?.online ? "前台应用：电视待机" : "前台应用：电视离线";
    else if (app?.available) label.textContent = `前台应用：${app.name}`;
    else label.textContent = app ? "前台应用：暂时无法识别" : "前台应用：暂时无法读取";
    if (app?.package) label.title = `${app.package}/${app.activity || ""}`;
  }

  function foreground(force = false) {
    if (writing || !visible() || !active(model.tv)) return;
    if (pending) return pending.promise;
    if (!force && Date.now() < nextRead) return;
    const job = { controller: new AbortController() };
    pending = job;
    job.promise = (async () => {
      let app;
      try {
        app = await read(job.controller.signal);
      } catch {
        app = null;
      }
      if (pending !== job) return;
      pending = null;
      if (!visible() || !active(model.tv)) return;
      failures = app?.available ? 0 : Math.min(failures + 1, 4);
      nextRead = Date.now() + (failures ? 15_000 * 2 ** (failures - 1) : 10_000);
      display(app);
      renderApps();
    })();
    return job.promise;
  }

  function status(version, tv, force = false) {
    if (version !== revision || writing) return;
    const waking = !active(model.tv) && active(tv);
    model.tv = tv;
    if (!active(tv) || waking) {
      suspend();
      failures = nextRead = 0;
      display(null);
    }
    render();
    foreground(force || waking);
  }

  // A delayed read must never revert a newer power or app command.
  async function command(request, appChange = false) {
    const version = ++revision;
    writing = true;
    suspend();
    try {
      const result = await request();
      if (version !== revision) return;
      writing = false;
      if (appChange) {
        if (result.powered_on && model.tv) model.tv = { ...model.tv, power: true, online: true };
        failures = 0;
        nextRead = result.foreground?.available ? Date.now() + 10_000 : 0;
        display(result.foreground || null);
        render();
        if (!result.foreground?.available) foreground(true);
      } else {
        status(version, result);
      }
      return result;
    } finally {
      if (version === revision) {
        writing = false;
        revision++;
      }
    }
  }

  return {
    status, foreground, command, suspend,
    retryNow() { nextRead = 0; },
    get version() { return revision; },
    get writing() { return writing; },
  };
}
