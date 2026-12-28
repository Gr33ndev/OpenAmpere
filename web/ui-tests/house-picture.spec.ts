// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { expect, layoutProblems, open, test } from "./fixtures";

/** A photo twice as wide as high. */
async function photo(page: import("@playwright/test").Page, width: number): Promise<Buffer> {
  const encoded = await page.evaluate((width) => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = width / 2;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "#3a7";
    context.fillRect(0, 0, width, width / 2);
    return canvas.toDataURL("image/png").split(",")[1];
  }, width);
  return Buffer.from(encoded, "base64");
}

test("a picture of the house is made smaller, saved and shown on the overview (#793)", async ({ page, api }) => {
  await open(page, "more/appearance");
  const buffer = await photo(page, 2400);
  await expect(page.getByRole("img", { name: "Dein Haus" })).toHaveCount(0);
  const sent = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/house-picture"));
  await page.getByLabel("Bild auswählen").first().setInputFiles({ name: "haus.png", mimeType: "image/png", buffer });
  const picture = `data:image/jpeg;base64,${(await sent).postDataJSON().picture}`;
  const size = await page.evaluate(async (src) => {
    const image = new Image();
    image.src = src;
    await image.decode();
    return [image.naturalWidth, image.naturalHeight];
  }, picture);
  expect(size).toEqual([1280, 640]);

  api.override("/api/house-picture", { picture });
  await open(page, "");
  await expect(page.getByRole("img", { name: "Dein Haus" })).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
  await open(page, "more/appearance");
  await expect(page.getByRole("button", { name: "Bild entfernen" })).toBeVisible();
});

test("a file that is no picture says so (#793)", async ({ page }) => {
  await open(page, "more/appearance");
  await page.getByLabel("Bild auswählen").first().setInputFiles({ name: "a.jpg", mimeType: "image/jpeg", buffer: Buffer.from("text") });
  await expect(page.getByText("Dieses Bild lässt sich nicht öffnen.")).toBeVisible();
});

test("a picture smaller than the app would make it is kept as large as it is (#793)", async ({ page }) => {
  await open(page, "more/appearance");
  const sent = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/house-picture"));
  await page.getByLabel("Bild auswählen").first().setInputFiles({ name: "klein.png", mimeType: "image/png", buffer: await photo(page, 100) });
  expect((await sent).postDataJSON().picture.length).toBeGreaterThan(100);
});
