"use client";

import { useState } from "react";
import { ApiError, login, register, type AuthUser } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

/** Login / register card shown when no valid soma_session cookie exists. */
export default function AuthScreen({ onAuth }: { onAuth: (u: AuthUser) => void }) {
  const { t, lang, setLang } = useI18n();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [orgName, setOrgName] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setError(null);
    setBusy(true);
    try {
      const user =
        mode === "login"
          ? await login(email.trim(), password)
          : await register(orgName.trim(), name.trim(), email.trim(), password);
      if (!user) {
        setError(mode === "login" ? t("authInvalid") : t("errorPrefix"));
      } else {
        onAuth(user);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t("errorPrefix"));
    } finally {
      setBusy(false);
    }
  };

  const input = (value: string, set: (v: string) => void, placeholder: string, type = "text") => (
    <input
      className="auth-input"
      type={type}
      value={value}
      onChange={(e) => set(e.target.value)}
      placeholder={placeholder}
      required
      autoComplete={type === "password" ? "current-password" : "off"}
    />
  );

  return (
    <div className="auth-wrap" dir={lang === "ar" ? "rtl" : "ltr"}>
      <div className="auth-card">
        <div className="auth-brand">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/logo-soma.jpeg" alt="SOMA" height={36} style={{ width: "auto" }} />
          <div className="auth-sub">{t("authRequired")}</div>
        </div>

        <div className="auth-tabs" role="tablist">
          {(["login", "register"] as const).map((m) => (
            <button
              key={m}
              role="tab"
              aria-selected={mode === m}
              className={mode === m ? "active" : ""}
              onClick={() => {
                setMode(m);
                setError(null);
              }}
            >
              {m === "login" ? t("tabLogin") : t("tabRegister")}
            </button>
          ))}
        </div>

        {error && <div className="error-banner">{error}</div>}

        <form className="auth-form" onSubmit={submit}>
          {mode === "register" && (
            <>
              {input(orgName, setOrgName, t("orgName"))}
              {input(name, setName, t("fullName"))}
            </>
          )}
          {input(email, setEmail, t("email"), "email")}
          {input(password, setPassword, t("password"), "password")}
          <button className="btn" type="submit" disabled={busy}>
            {mode === "login" ? t("signIn") : t("createAccount")}
          </button>
        </form>

        <div className="auth-lang">
          {(["fr", "en", "ar"] as const).map((l) => (
            <button
              key={l}
              className={lang === l ? "active" : ""}
              onClick={() => setLang(l)}
            >
              {l.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
