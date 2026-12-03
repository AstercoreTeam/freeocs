// Pause a frozen renderer through CDP and print the JS stack.
const url = process.argv[2];
const ws = new WebSocket(url);
let nextId = 0;
const send = (method, params = {}) => ws.send(JSON.stringify({ id: ++nextId, method, params }));

ws.onopen = () => {
  send("Debugger.enable");
  setTimeout(() => send("Debugger.pause"), 500);
};

ws.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.method === "Debugger.paused") {
    const frames = message.params.callFrames || [];
    console.log("PAUSED reason:", message.params.reason);
    frames.slice(0, 30).forEach((frame, index) => {
      const name = frame.functionName || "(anonymous)";
      console.log(`#${index} ${name} @ ${frame.url}:${frame.lineNumber + 1}:${frame.columnNumber + 1}`);
    });
    ws.close();
    process.exit(0);
  }
};

ws.onerror = (error) => {
  console.log("WS ERROR", error.message || error);
};

setTimeout(() => {
  console.log("TIMEOUT no pause event");
  process.exit(1);
}, 15000);
