// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { useRef, useState } from "react";
import type { AuthStatus } from "./api";
import { deleteJson, putJson, useResource } from "./api";
import { t } from "./i18n";
import { Button, toast } from "./ui";

type Picture = { picture: string | null };
const MAX_WIDTH = 1280;
const MAX_BYTES = 480_000; // a little less than the server takes (housepicture.py)

/** The picture is private: asked for only after login, else the login would open by itself. */
function usePicture() {
  const { data: auth } = useResource<AuthStatus>("/api/auth/status");
  return useResource<Picture>(auth?.authenticated ? "/api/house-picture" : null);
}

/** The owner's house above the energy flow (#793); nothing without a picture. */
export function HousePicture() {
  const { data } = usePicture();
  return data?.picture ? <img className="house-picture" src={data.picture} alt={t("overview.housePicture.alt")} /> : null;
}

function read(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file); // the app's content policy allows data:, not blob:
  });
}

/** The photo drawn anew and smaller, as base64 of a JPEG. That leaves out what the camera stored, such as the place. */
async function smaller(file: File): Promise<string> {
  const image = new Image();
  image.src = await read(file);
  await image.decode();
  for (let width = Math.min(MAX_WIDTH, image.naturalWidth); width >= Math.min(160, image.naturalWidth); width = Math.round(width * 0.75)) {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = Math.max(1, Math.round((image.naturalHeight * width) / image.naturalWidth));
    const context = canvas.getContext("2d");
    if (!context) break;
    context.fillStyle = "#fff"; // a picture with transparent parts would turn black
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0, canvas.width, canvas.height);
    const encoded = canvas.toDataURL("image/jpeg", 0.82).split(",")[1] ?? "";
    if (encoded && encoded.length * 0.75 <= MAX_BYTES) return encoded;
  }
  throw new Error("too large");
}

/** Choosing and removing the picture, on the page "Darstellung". */
export function HousePictureCard() {
  const { data, setData } = usePicture();
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<Picture>) => {
    setBusy(true);
    try {
      setData(await work());
      toast(t("common.saved"));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };
  const choose = (file: File | undefined) => {
    if (file) void run(async () => {
      const picture = await smaller(file).catch(() => { throw new Error(t("overview.housePicture.unreadable")); });
      return putJson<Picture>("/api/house-picture", { picture });
    });
  };
  return (
    <div className="card form">
      <h2>{t("overview.housePicture.title")}</h2>
      <p className="hint">{t("overview.housePicture.hint")}</p>
      {data?.picture && <img className="house-picture" src={data.picture} alt={t("overview.housePicture.alt")} />}
      <input ref={input} type="file" accept="image/*" hidden aria-label={t("overview.housePicture.choose")}
        onChange={(e) => { choose(e.target.files?.[0]); e.target.value = ""; }} />
      <Button variant="secondary" busy={busy} onClick={() => input.current?.click()}>
        {data?.picture ? t("overview.housePicture.change") : t("overview.housePicture.choose")}</Button>
      {data?.picture && <Button variant="secondary" disabled={busy} onClick={() => void run(() => deleteJson<Picture>("/api/house-picture"))}>
        {t("overview.housePicture.remove")}</Button>}
    </div>
  );
}
