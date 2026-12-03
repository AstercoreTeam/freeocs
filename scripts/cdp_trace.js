// Trace a page through CDP: start the agent, log console/network until it freezes.
const url = process.argv[2];
const ws = new WebSocket(url);
let nextId = 0;
const started = Date.now();
const stamp = () => `${((Date.now() - started) / 1000).toFixed(1)}s`;
const send = (method, params = {}) => ws.send(JSON.stringify({ id: ++nextId, method, params }));

ws.onopen = () => {
  send("Runtime.enable");
  send("Log.enable");
  send("Network.enable");
  send("Page.enable");
  setTimeout(() => {
    send("Runtime.evaluate", {
      expression: "(() => { const b = document.querySelector('#freeocs-ucampus-panel [data-foc=\"start\"]');"
        + " if (!b) return 'no-panel'; b.click(); return 'clicked'; })()",
      returnByValue: true,
    });
    console.log(`${stamp()} start clicked`);
  }, 800);
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  const method = message.method;
  if (method === "Runtime.consoleAPICalled") {
    const args = (message.params.args || []).map((a) => a.value ?? a.description ?? "").join(" ");
    const text = String(args).replace(/\s+/g, " ").slice(0, 180);
    if (text) console.log(`${stamp()} [${message.params.type}] ${text}`);
  } else if (method === "Log.entryAdded") {
    console.log(`${stamp()} [log:${message.params.entry.level}] ${String(message.params.entry.text).slice(0, 200)}`);
  } else if (method === "Runtime.exceptionThrown") {
    const details = message.params.exceptionDetails;
    console.log(`${stamp()} [exception] ${String(details.text || "").slice(0, 160)} ${String(details.exception?.description || "").slice(0, 200)}`);
  } else if (method === "Network.requestWillBeSent") {
    const request = message.params.request;
    if (!/\.(png|jpg|jpeg|gif|svg|woff2?|ttf|css)(\?|$)/i.test(request.url)) {
      console.log(`${stamp()} [req] ${request.method} ${request.url.slice(0, 160)}`);
    }
  } else if (method === "Network.loadingFailed") {
    console.log(`${stamp()} [fail] ${message.params.errorText}`);
  } else if (method === "Page.frameNavigated") {
    console.log(`${stamp()} [nav] ${message.params.frame.url.slice(0, 160)}`);
  } else if (method === "Inspector.targetCrashed") {
    console.log(`${stamp()} [CRASH]`);
  } else if (message.id) {
    const text = JSON.stringify(message.result || message.error || {}).slice(0, 300);
    console.log(`${stamp()} <<< #${message.id} ${text}`);
  }
};

ws.onerror = (error) => console.log("WS ERROR", error.message || error);

setTimeout(() => {
  console.log(`${stamp()} TIMEOUT end of trace`);
  process.exit(0);
}, 150000);
