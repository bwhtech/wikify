import { expect, test } from "../helpers/test";

test.describe("app shell", () => {
	test("SH-01 the sidebar folds from its edge handle or Ctrl+/ and remembers it @functional @shell", async ({
		page,
	}) => {
		await page.goto("/wikify/projects");
		await page.evaluate(() => localStorage.setItem("sidebar-collapsed", "false"));
		await page.reload();
		const projects = page.getByRole("link", { name: "Projects" });
		await expect(projects).toContainText("Projects");

		const sidebar = page.locator("[data-slot=sidebar]");
		const box = await sidebar.boundingBox();
		await page.mouse.move(box.x + box.width, box.y + box.height / 2);
		const arrow = page.getByRole("button", { name: "Collapse sidebar" });
		await expect(arrow).toBeVisible();
		await arrow.click();
		await expect(sidebar).toHaveAttribute("data-state", "collapsed");

		await page.reload();
		await expect(sidebar).toHaveAttribute("data-state", "collapsed");

		await page.keyboard.press("Control+/");
		await expect(sidebar).toHaveAttribute("data-state", "expanded");
	});
});
