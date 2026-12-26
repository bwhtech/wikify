import { onUnmounted, watch } from "vue";
import { io } from "socket.io-client";
import { useTimeoutFn } from "@vueuse/core";
import { socketio_port } from "../../../../sites/common_site_config.json";
import { getCachedListResource, getCachedResource } from "frappe-ui";
import { answerCurrentView } from "@/data/currentView";

const CATCH_UP_AFTER = 2_000;

let socket = null;
// Components per room, because a page that opens can join before the one that closes leaves.
const rooms = new Map();

export function initSocket() {
	const host = window.location.hostname;
	const siteName = window.site_name;
	const port = window.location.port ? `:${socketio_port}` : "";
	const protocol = port ? "http" : "https";
	const url = `${protocol}://${host}${port}/${siteName}`;

	socket = io(url, {
		withCredentials: true,
		reconnectionAttempts: 5,
	});

	// A new connection is in no room.
	socket.on("connect", () => {
		for (const room of rooms.keys()) socket.emit("doc_subscribe", ...JSON.parse(room));
	});

	// frappe-ui resource auto-refetch on server-side doc updates.
	socket.on("refetch_resource", (data) => {
		if (data.cache_key) {
			const resource =
				getCachedResource(data.cache_key) || getCachedListResource(data.cache_key);
			if (resource) {
				resource.reload();
			}
		}
	});

	socket.on("wikify_current_view", answerCurrentView);

	return socket;
}

export function useSocket() {
	return socket;
}

/** Hear the events of these documents while the component is shown. The server checks that the user
 *  may read each one first, and never says when it is done. `refresh` runs a bit later, also after a
 *  new connection, to show what changed before that. */
export function useDocRooms(doctype, names, refresh) {
	const joined = new Set();
	const sync = (wanted) => {
		for (const name of joined) if (!wanted.includes(name)) leave(name);
		for (const name of wanted) if (!joined.has(name)) join(name);
	};
	const join = (name) => {
		joined.add(name);
		enter(doctype, name);
	};
	const leave = (name) => {
		joined.delete(name);
		exit(doctype, name);
	};
	watch(names, sync, { immediate: true });
	onUnmounted(() => sync([]));
	if (!refresh) return;
	const { start } = useTimeoutFn(refresh, CATCH_UP_AFTER);
	socket?.on("connect", start);
	onUnmounted(() => socket?.off("connect", start));
}

function enter(doctype, name) {
	const room = JSON.stringify([doctype, name]);
	const members = rooms.get(room) || 0;
	rooms.set(room, members + 1);
	if (!members && socket?.connected) socket.emit("doc_subscribe", doctype, name);
}

function exit(doctype, name) {
	const room = JSON.stringify([doctype, name]);
	const members = rooms.get(room) - 1;
	if (members) {
		rooms.set(room, members);
		return;
	}
	rooms.delete(room);
	if (socket?.connected) socket.emit("doc_unsubscribe", doctype, name);
}
