import { invoke } from "@tauri-apps/api/core";

export type Account = { name: string; email: string };
export type Level = "beginner" | "comfortable" | "expert";
export type Style = "short" | "detailed";
export type Profile = {
    role: string;
    goals: string[];
    tools: string;
    level: Level;
    style: Style;
};
export type Settings = {
    theme: "system" | "light" | "dark";
    follow: "locked" | "smooth" | "floaty" | "bouncy";
};
const K = { account: "iris.account", profile: "iris.profile", settings: "iris.settings" };

function read<T>(key: string): T | null {
    try {
        const raw = localStorage.getItem(key);
        return raw ? (JSON.parse(raw) as T) : null;
    } catch {
        return null;
    }
}

function write(key: string, value: unknown) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
    } catch {
        /* storage unavailable */
    }
}

/** Hand the profile to the Rust side, so every question Iris sends carries it. */
export async function syncPrefs() {
    try {
        await invoke("set_prefs", { json: JSON.stringify({ profile: store.profile() }) });
    } catch {
        /* not running inside Tauri */
    }
}

export const store = {
    account: () => read<Account>(K.account),
    profile: () => read<Profile>(K.profile),
    settings: (): Settings => ({ theme: "system", follow: "smooth", ...(read<Settings>(K.settings) ?? {}) }),
    saveAccount: (a: Account) => write(K.account, a),
    saveProfile: (p: Profile) => {
        write(K.profile, p);
        void syncPrefs();
    },
    saveSettings: (s: Settings) => write(K.settings, s),
    clearAll: () => {
        Object.values(K).forEach((k) => localStorage.removeItem(k));
        void syncPrefs();
    },
};

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/**
 * Stand-in for real accounts. Nothing is sent anywhere, and the password is NOT stored.
 * When the backend and database exist, only this object needs to change.
 */
export const auth = {
    async signUp(name: string, email: string, password: string): Promise<Account> {
        if (!name.trim()) throw new Error("Please enter your name.");
        if (!EMAIL.test(email.trim())) throw new Error("That email doesn't look right.");
        if (password.length < 8) throw new Error("Use at least 8 characters for your password.");
        const account = { name: name.trim(), email: email.trim().toLowerCase() };
        store.saveAccount(account);
        return account;
    },

    async logIn(email: string, _password: string): Promise<Account> {
        const account = store.account();
        if (!account || account.email !== email.trim().toLowerCase()) {
            throw new Error("There's no account with that email on this computer yet. Create one first.");
        }
        return account;
    },

    logOut() {
        localStorage.removeItem(K.account);
    },
};