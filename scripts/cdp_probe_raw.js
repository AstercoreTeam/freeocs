// Probe a possibly frozen renderer: log every CDP message.
const url = process.argv[2];
const ws = new WebSocket(url);
let nextId = 0;
const send = (method, params = {}) => {
  const id = ++nextId;
  console.log(`>>> #${id} ${method}`);
  ws.send(JSON.stringify({ id, method, params }));
};

ws.onopen = () => {
  send("Runtime.enable");
  send("Runtime.evaluate", { expression: "1+1", returnByValue: true });
  send("Debugger.enable");
  setTimeout(() => send("Debugger.pause"), 1500);
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.id) {
    const text = JSON.stringify(message.result || message.error || {}).slice(0, 400);
    console.log(`<<< #${message.id} ${text}`);
  } else if (message.method === "Debugger.paused") {
    const frames = message.params.callFrames || [];
    console.log("PAUSED reason:", message.params.reason);
    frames.slice(0, 30).forEach((frame, index) => {
      console.log(`#${index} ${frame.functionName || "(anonymous)"} @ ${frame.url}:${frame.lineNumber + 1}:${frame.columnNumber + 1}`);
    });
  } else if (message.method === "Runtime.exceptionThrown") {
    console.log("EXCEPTION", JSON.stringify(message.params.exceptionDetails).slice(0, 300));
  } else if (message.method === "Runtime.consoleAPICalled") {
    const args = (message.params.args || []).map((arg) => arg.value ?? arg.description ?? "").join(" ");
    console.log(`[console:${message.params.type}] ${String(args).slice(0, 200)}`);
  } else if (message.method !== "Runtime.executionContextCreated") {
    console.log("EVENT", message.method);
  }
};

ws.onerror = (error) => console.log("WS ERROR", error.message || error);

setTimeout(() => {
  console.log("TIMEOUT");
  process.exit(1);
}, 12000);
