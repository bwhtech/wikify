import { afterEach, test } from "node:test";
import assert from "node:assert/strict";
import { uploadPdf } from "../src/utils/uploadPdf.js";

const SIGNED_IN = "system_user=yes; user_id=reader%40example.com";
const FILE = new File(["%PDF-1.7"], "report.pdf");

/** Answer the next upload the way the browser does. Status 0 means the request never arrived. */
function answerWith(status, body = {}, cookie = SIGNED_IN) {
  globalThis.window = { csrf_token: "token" };
  globalThis.document = { cookie };
  globalThis.XMLHttpRequest = class {
    upload = {};
    open() {}
    setRequestHeader() {}
    send() {
      this.status = status;
      this.responseText =
        typeof body === "string" ? body : JSON.stringify(body);
      this.upload.onprogress({ lengthComputable: true, loaded: 1, total: 2 });
      if (status) this.onload();
      else this.onerror();
    }
  };
}

function serverSays(exc_type, message) {
  return {
    exc_type,
    _server_messages: JSON.stringify([JSON.stringify({ message })]),
  };
}

async function failure(status, body, cookie) {
  answerWith(status, body, cookie);
  return uploadPdf(FILE, () => {}).then(
    () => assert.fail("the upload did not fail"),
    (error) => error
  );
}

afterEach(() => {
  delete globalThis.window;
  delete globalThis.document;
  delete globalThis.XMLHttpRequest;
});

test("an upload gives the file and its progress", async () => {
  answerWith(200, { message: { file_url: "/private/files/report.pdf" } });
  const progress = [];
  const file = await uploadPdf(FILE, (percent) => progress.push(percent));
  assert.equal(file.file_url, "/private/files/report.pdf");
  assert.deepEqual(progress, [50]);
});

test("a refused PDF keeps the message of the server and is not offered again", async () => {
  const message = "report.pdf is damaged or is not a real PDF.";
  const error = await failure(417, serverSays("PdfRefusedError", message));
  assert.deepEqual(error, { messages: [message], isBadFile: true, text: "" });
});

test("only a bad file is called a bad file", async () => {
  for (const [status, body, text] of [
    [0, "", /Could not reach the server/],
    [400, serverSays("CSRFTokenError", "Invalid Request"), /session has ended/],
    [401, serverSays("SessionExpired", "Session Expired"), /session has ended/],
    [
      403,
      serverSays("PermissionError", "No access to <b>Wikify Import</b>"),
      /not allowed/,
    ],
    [403, "<html>Forbidden</html>", /not allowed/],
    [
      500,
      serverSays("OSError", "File  does not exist"),
      /server could not save/,
    ],
    [502, "<html>Bad Gateway</html>", /not available right now/],
    [200, "<html>Sign in</html>", /server could not save/],
  ]) {
    const error = await failure(status, body);
    assert.match(error.text, text);
    assert.equal(error.isBadFile, false);
    assert.doesNotMatch(error.text, /damaged|real PDF/);
  }
});

test("a refusal after the session ended asks the user to sign in", async () => {
  for (const cookie of ["", "sid=x; user_id=Guest", "user_id=Guest; lang=en"]) {
    const error = await failure(403, { exc_type: "PermissionError" }, cookie);
    assert.match(error.text, /session has ended/);
  }
});

test("a file over the limit of the server is not offered again", async () => {
  const proxy = await failure(413, "<html>Request Entity Too Large</html>");
  assert.match(proxy.text, /too large/);
  assert.equal(proxy.isBadFile, true);
  const limit = "File size exceeded the maximum allowed size of 25.0 MB";
  const frappe = await failure(
    417,
    serverSays("MaxFileSizeReachedError", limit)
  );
  assert.deepEqual(frappe, { messages: [limit], isBadFile: true, text: "" });
});

test("an aborted upload stops the request", async () => {
  answerWith(200);
  const requests = [];
  globalThis.XMLHttpRequest.prototype.send = function () {
    requests.push(this);
  };
  globalThis.XMLHttpRequest.prototype.abort = function () {
    this.isAborted = true;
    this.onabort();
  };
  const abort = new AbortController();
  const upload = uploadPdf(FILE, () => {}, abort.signal);
  abort.abort();
  await assert.rejects(upload, { name: "AbortError" });
  assert.equal(requests[0].isAborted, true);
});

test("an upload that arrived in full is not aborted, so its file can be deleted", async () => {
  answerWith(200);
  let request;
  globalThis.XMLHttpRequest.prototype.send = function () {
    request = this;
  };
  globalThis.XMLHttpRequest.prototype.abort = () => assert.fail("aborted");
  const abort = new AbortController();
  const upload = uploadPdf(FILE, () => {}, abort.signal);
  request.upload.onload();
  abort.abort();
  request.status = 200;
  request.responseText = JSON.stringify({ message: { name: "FILE-1" } });
  request.onload();
  assert.deepEqual(await upload, { name: "FILE-1" });
});
