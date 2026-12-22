import { io } from "socket.io-client";
import { socketio_port } from "../../../../sites/common_site_config.json";
import { getCachedListResource, getCachedResource } from "frappe-ui";
import { answerCurrentView } from "@/data/currentView";

let socket = null;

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

	// Import progress goes only to sockets in this room, which the server opens to readers of imports.
	socket.on("connect", () => socket.emit("doctype_subscribe", "Wikify Import"));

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
