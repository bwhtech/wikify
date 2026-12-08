import { io } from "socket.io-client";
import { getCachedListResource, getCachedResource } from "frappe-ui";

let socket = null;

export function initSocket() {
	const host = window.location.hostname;
	const siteName = window.site_name;
	const port = window.location.port ? `:${window.socketio_port}` : "";
	const protocol = port ? "http" : "https";
	const url = `${protocol}://${host}${port}/${siteName}`;

	socket = io(url, {
		withCredentials: true,
		reconnectionAttempts: 5,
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

	return socket;
}

export function useSocket() {
	return socket;
}
