// submit() rejects when the call fails. This resolves to null, and the error stays on `call.error`.
export function send(call, params) {
	return call.submit(params).catch(() => null);
}
