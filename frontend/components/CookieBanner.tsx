"use client";

import { useEffect, useState } from "react";
import styles from "./CookieBanner.module.css";

const STORAGE_KEY = "callboxai_cookie_choice";

export function CookieBanner() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    try {
      if (!window.localStorage.getItem(STORAGE_KEY)) {
        setVisible(true);
      }
    } catch {
      setVisible(true);
    }
  }, []);

  function choose(value: "accepted" | "declined") {
    try {
      window.localStorage.setItem(STORAGE_KEY, value);
    } catch {
      // stockage indisponible — on masque quand même le bandeau pour cette visite
    }
    setVisible(false);
  }

  if (!visible) return null;

  return (
    <div className={styles.banner} role="dialog" aria-label="Préférences de cookies">
      <p className={styles.text}>
        Ce site utilise des cookies de mesure d&apos;audience, pour comprendre comment améliorer l&apos;expérience.
        Aucune donnée n&apos;est jamais revendue.{" "}
        <a href="/politique-confidentialite" className={styles.link}>En savoir plus</a>
      </p>
      <div className={styles.actions}>
        <button className={styles.secondary} onClick={() => choose("declined")}>
          Refuser
        </button>
        <button className={styles.primary} onClick={() => choose("accepted")}>
          Accepter
        </button>
      </div>
    </div>
  );
}
