import createDOMPurify from "dompurify";

const purifier = createDOMPurify(window);

purifier.addHook("afterSanitizeAttributes", (node) => {
	if (node.hasAttribute("target")) node.setAttribute("rel", "noopener noreferrer");
});

const WIKI_PAGE = {
	ADD_TAGS: ["iframe"],
	ADD_ATTR: ["allow", "allowfullscreen", "referrerpolicy", "sandbox", "target"],
	FORBID_TAGS: ["form", "style"],
	// These open an element in the browser's top layer, over the whole app.
	FORBID_ATTR: ["popover", "popovertarget", "popovertargetaction", "command", "commandfor"],
};

// Wiki sanitizes its rendered pages only from 3.7, and Wikify supports 3.0 and up.
export function sanitizeHtml(html) {
	return purifier.sanitize(html || "", WIKI_PAGE);
}
