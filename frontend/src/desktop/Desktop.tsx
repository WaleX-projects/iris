import { useEffect, useState, type FormEvent } from "react";
import { invoke } from "@tauri-apps/api/core";
import { auth, store, syncPrefs, type Account, type Level, type Profile, type Style,type Settings } from "./store";
import { House, User, Palette, ShieldCheck, Settings as SettingsIcon, type LucideIcon } from "lucide-react";
import { applyTheme } from "../theme";
import "./desktop.css";

type Screen = "welcome" | "signup" | "login" | "onboarding" | "app";
type Tab = "home" | "profile" | "appearance" | "privacy" | "account";
type StepProps = { p: Profile; set: (patch: Partial<Profile>) => void };

const PRESET_ROLES = ["Student", "Developer", "Designer", "Teacher", "Accountant", "Business owner"];
const GOALS = [
  "Learning new software",
  "Getting work done faster",
  "Studying and understanding concepts",
  "Setting up accounts and tools",
  "Fixing errors and problems",
];
const LEVELS: { id: Level; title: string; text: string }[] = [
  { id: "beginner", title: "I'm new to this", text: "Explain things simply, without jargon." },
  { id: "comfortable", title: "I'm comfortable", text: "Skip the very basics." },
  { id: "expert", title: "I'm advanced", text: "Be brief. I know my way around." },
];
const STYLES: { id: Style; title: string; text: string }[] = [
  { id: "short", title: "Short and to the point", text: "One or two sentences at a time." },
  { id: "detailed", title: "Step by step", text: "A bit more explanation along the way." },
];

const EXAMPLES: Record<string, string[]> = {
  Student: ["How do I add page numbers in Word?", "Where do I submit an assignment on my school portal?"],
  Developer: ["How do I create a new branch in GitHub?", "Where do I find my API keys in this dashboard?"],
  Designer: ["Where is the pen tool in Figma?", "How do I export this frame as a PNG?"],
  Teacher: ["How do I share my screen in Zoom?", "How do I make a quiz in Google Forms?"],
  Accountant: ["How do I make a pivot table in Excel?", "How do I run a trial balance in my accounting app?"],
  "Business owner": ["How do I send an invoice from my accounting app?", "How do I set up my business profile on Google?"],
};
const FALLBACK_EXAMPLES = ["How do I change my screen resolution?", "Where do I find this setting?"];
const EMPTY_PROFILE: Profile = { role: "", goals: [], tools: "", level: "comfortable", style: "short" };

export default function Desktop() {
  const [account, setAccount] = useState<Account | null>(() => store.account());
  const [profile, setProfile] = useState<Profile | null>(() => store.profile());
  const [screen, setScreen] = useState<Screen>(() => {
    if (!store.account()) return "welcome";
    return store.profile() ? "app" : "onboarding";
  });

  useEffect(() => {
    
    void syncPrefs(); // hand the saved profile to the Rust side
  }, []);

  const finishAuth = (a: Account) => {
    setAccount(a);
    setScreen(store.profile() ? "app" : "onboarding");
  };

  const finishOnboarding = (p: Profile) => {
    store.saveProfile(p);
    setProfile(p);
    setScreen("app");
  };

  const logOut = () => {
    auth.logOut();
    setAccount(null);
    setScreen("welcome");
  };

  const wipe = () => {
    store.clearAll();
    setAccount(null);
    setProfile(null);
    setScreen("welcome");
  };

  if (screen === "welcome") {
    return (
      <div className="center">
        <div className="logo" />
        <h1>Meet Iris</h1>
        <p className="lede">
          A friendly guide that lives on your screen. Ask out loud, and Iris shows you exactly where to click.
        </p>
        <button className="btn primary wide" onClick={() => setScreen("signup")}>
          Create account
        </button>
        <button className="btn ghost wide" onClick={() => setScreen("login")}>
          I already have an account
        </button>
      </div>
    );
  }

  if (screen === "signup" || screen === "login") {
    return (
      <AuthForm
        mode={screen}
        onDone={finishAuth}
        onSwitch={() => setScreen(screen === "signup" ? "login" : "signup")}
        onBack={() => setScreen("welcome")}
      />
    );
  }

  if (screen === "onboarding") {
    return <Onboarding name={account?.name ?? ""} initial={profile} onDone={finishOnboarding} />;
  }

  return (
    <Shell
      account={account}
      profile={profile}
      onProfile={(p) => {
        store.saveProfile(p);
        setProfile(p);
      }}
      onLogOut={logOut}
      onWipe={wipe}
    />
  );
}

/* ---------------- sign up / log in ---------------- */

function AuthForm(props: {
  mode: "signup" | "login";
  onDone: (a: Account) => void;
  onSwitch: () => void;
  onBack: () => void;
}) {
  const signup = props.mode === "signup";
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      props.onDone(signup ? await auth.signUp(name, email, password) : await auth.logIn(email, password));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="center">
      <form className="card form" onSubmit={submit}>
        <h2>{signup ? "Create your account" : "Welcome back"}</h2>
        {signup && (
          <label>
            Your name
            <input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
          </label>
        )}
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus={!signup} />
        </label>
        <label>
          Password
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={signup ? "At least 8 characters" : ""}
          />
        </label>
        {error && <p className="error">{error}</p>}
        <button className="btn primary wide" disabled={busy}>
          {signup ? "Continue" : "Log in"}
        </button>
        <p className="small">
          {signup ? "Already have an account? " : "New to Iris? "}
          <button type="button" className="link" onClick={props.onSwitch}>
            {signup ? "Log in" : "Create one"}
          </button>
        </p>
        <button type="button" className="link muted" onClick={props.onBack}>
          Back
        </button>
      </form>
    </div>
  );
}

/* ---------------- onboarding ---------------- */

function Onboarding(props: { name: string; initial: Profile | null; onDone: (p: Profile) => void }) {
  const [step, setStep] = useState(0);
  const [p, setP] = useState<Profile>(props.initial ?? EMPTY_PROFILE);
  const set = (patch: Partial<Profile>) => setP((old) => ({ ...old, ...patch }));
  const last = 3;
  const canNext = step === 0 ? p.role.trim().length > 0 : true;
  const first = props.name.split(" ")[0];

  const titles = [
    `Nice to meet you${first ? ", " + first : ""}. What do you do?`,
    "What would you like help with?",
    "How should Iris explain things?",
    "How Iris treats your privacy",
  ];

  return (
    <div className="center">
      <div className="card wizard">
        <div className="progress">
          {titles.map((_, i) => (
            <span key={i} className={i <= step ? "on" : ""} />
          ))}
        </div>
        <h2>{titles[step]}</h2>

        {step === 0 && <StepRole p={p} set={set} />}
        {step === 1 && <StepGoals p={p} set={set} />}
        {step === 2 && <StepStyle p={p} set={set} />}
        {step === 3 && (
          <ul className="facts">
            <li>
              <b>Your screen</b> is only captured at the moment you press the hotkey, and a small flash tells you when.
            </li>
            <li>
              <b>Your microphone</b> is only on while you hold the hotkey.
            </li>
            <li>
              <b>Iris never clicks for you.</b> It shows you where to click, and you stay in control.
            </li>
            <li>
              <b>What you told Iris</b> in these steps helps it pick the right level and examples. You can change it any
              time in Profile.
            </li>
          </ul>
        )}

        <div className="row">
          <button className="btn ghost" disabled={step === 0} onClick={() => setStep(step - 1)}>
            Back
          </button>
          {step < last ? (
            <button className="btn primary" disabled={!canNext} onClick={() => setStep(step + 1)}>
              Next
            </button>
          ) : (
            <button className="btn primary" onClick={() => props.onDone({ ...p, role: p.role.trim(), tools: p.tools.trim() })}>
              Start using Iris
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function StepRole({ p, set }: StepProps) {
  const [otherMode, setOtherMode] = useState(p.role !== "" && !PRESET_ROLES.includes(p.role));
  return (
    <>
      <div className="chips">
        {PRESET_ROLES.map((r) => (
          <button
            key={r}
            className={"chip" + (!otherMode && p.role === r ? " on" : "")}
            onClick={() => {
              setOtherMode(false);
              set({ role: r });
            }}
          >
            {r}
          </button>
        ))}
        <button
          className={"chip" + (otherMode ? " on" : "")}
          onClick={() => {
            setOtherMode(true);
            set({ role: "" });
          }}
        >
          Something else
        </button>
      </div>
      {otherMode && (
        <input
          className="text"
          placeholder="For example: nurse, photographer, farmer"
          value={p.role}
          maxLength={60}
          onChange={(e) => set({ role: e.target.value })}
          autoFocus
        />
      )}
    </>
  );
}

function StepGoals({ p, set }: StepProps) {
  const toggle = (g: string) =>
    set({ goals: p.goals.includes(g) ? p.goals.filter((x) => x !== g) : [...p.goals, g] });
  return (
    <>
      <div className="chips">
        {GOALS.map((g) => (
          <button key={g} className={"chip" + (p.goals.includes(g) ? " on" : "")} onClick={() => toggle(g)}>
            {g}
          </button>
        ))}
      </div>
      <label className="field">
        Tools you use most (optional)
        <input
          className="text"
          placeholder="For example: Excel, VS Code, Figma, Zoom"
          value={p.tools}
          maxLength={160}
          onChange={(e) => set({ tools: e.target.value })}
        />
      </label>
    </>
  );
}

function StepStyle({ p, set }: StepProps) {
  return (
    <>
      <div className="options">
        {LEVELS.map((l) => (
          <button key={l.id} className={"option" + (p.level === l.id ? " on" : "")} onClick={() => set({ level: l.id })}>
            <b>{l.title}</b>
            <span>{l.text}</span>
          </button>
        ))}
      </div>
      <div className="options two">
        {STYLES.map((s) => (
          <button key={s.id} className={"option" + (p.style === s.id ? " on" : "")} onClick={() => set({ style: s.id })}>
            <b>{s.title}</b>
            <span>{s.text}</span>
          </button>
        ))}
      </div>
    </>
  );
}

/* ---------------- the app (home + settings) ---------------- */

function Shell(props: {
  account: Account | null;
  profile: Profile | null;
  onProfile: (p: Profile) => void;
  onLogOut: () => void;
  onWipe: () => void;
}) {
  const [tab, setTab] = useState<Tab>("home");
    const tabs: [Tab, string, LucideIcon][] = [
    ["home", "Home", House],
    ["profile", "Profile", User],
    ["appearance", "Appearance", Palette],
    ["privacy", "Privacy", ShieldCheck],
    ["account", "Account", SettingsIcon],
  ];

  return (
    <div className="shell">
      <nav className="side">
        <div className="brand">
          <span className="logo small" /> Iris
        </div>
                {tabs.map(([id, name, Icon]) => (
          <button key={id} className={"nav" + (tab === id ? " on" : "")} onClick={() => setTab(id)}>
            <Icon size={16} strokeWidth={1.75} /> {name}
          </button>
        ))}
      </nav>
      <main className="main">
        {tab === "home" && <Home account={props.account} profile={props.profile} />}
        {tab === "profile" && <ProfileTab profile={props.profile} onSave={props.onProfile} />}
        {tab === "appearance" && <Appearance />}
        {tab === "privacy" && <Privacy onWipe={props.onWipe} />}
        {tab === "account" && <AccountTab account={props.account} onLogOut={props.onLogOut} />}
      </main>
    </div>
  );
}

function Home({ account, profile }: { account: Account | null; profile: Profile | null }) {
  const first = account?.name.split(" ")[0] ?? "";
  const examples = (profile && EXAMPLES[profile.role]) || FALLBACK_EXAMPLES;
  return (
    <>
      <h1>Hi{first ? ", " + first : ""}</h1>
      <p className="lede left">Iris is running. You can close this window; Iris keeps working next to your cursor.</p>
      <div className="card hero">
        <div className="keys">
          <kbd>Alt</kbd> + <kbd>Z</kbd>
        </div>
        <p>
          Hold it, ask your question out loud, then let go. Iris looks at your screen, answers, and points to what to
          click.
        </p>
      </div>
      <h3>Try asking</h3>
      
      <ul className="examples">
        {examples.map((e) => (
          <li key={e}>“{e}”</li>
        ))}
      </ul>
        <h3>Troubleshooting</h3>
      <button className="btn ghost" onClick={() => invoke("calibrate")}>
        Show drawing alignment test
      </button>
    </>
  );
}

function ProfileTab({ profile, onSave }: { profile: Profile | null; onSave: (p: Profile) => void }) {
  const [p, setP] = useState<Profile>(profile ?? EMPTY_PROFILE);
  const [saved, setSaved] = useState(false);
  const set = (patch: Partial<Profile>) => {
    setSaved(false);
    setP((old) => ({ ...old, ...patch }));
  };
  return (
    <>
      <h1>Profile</h1>
      <p className="lede left">This is what Iris knows about you. It uses it to pick the right level and examples.</p>
      <h3>What you do</h3>
      <StepRole p={p} set={set} />
      <h3>What you want help with</h3>
      <StepGoals p={p} set={set} />
      <h3>How Iris explains things</h3>
      <StepStyle p={p} set={set} />
      <div className="row left">
        <button
          className="btn primary"
          disabled={!p.role.trim()}
          onClick={() => {
            onSave({ ...p, role: p.role.trim(), tools: p.tools.trim() });
            setSaved(true);
          }}
        >
          Save
        </button>
        {saved && <span className="ok">Saved</span>}
      </div>
    </>
  );
}

function Appearance() {
  const [settings, setSettings] = useState(store.settings());

  const save = (patch: Partial<Settings>) => {
    const next = { ...settings, ...patch };
    setSettings(next);
    store.saveSettings(next);
    applyTheme(); // the overlay window follows through the storage event
  };

  const themes: { id: Settings["theme"]; title: string; text: string }[] = [
    { id: "system", title: "Match my system", text: "Light or dark, like the rest of your computer." },
    { id: "light", title: "Light", text: "Soft porcelain surfaces." },
    { id: "dark", title: "Dark", text: "Deep forest surfaces." },
  ];
  const follows: { id: Settings["follow"]; title: string; text: string }[] = [
    { id: "smooth", title: "Smooth", text: "Glides to your cursor, no bounce." },
    { id: "floaty", title: "Floaty", text: "A slower, softer trail." },
    { id: "locked", title: "Locked", text: "Stays right on your cursor." },
    { id: "bouncy", title: "Bouncy", text: "Springs past and settles." },
  ];

  return (
    <>
      <h1>Appearance</h1>
      <p className="lede left">Choose how Iris looks and moves.</p>

      <h3>Theme</h3>
      <div className="options">
        {themes.map((c) => (
          <button key={c.id} className={"option" + (settings.theme === c.id ? " on" : "")} onClick={() => save({ theme: c.id })}>
            <b>{c.title}</b>
            <span>{c.text}</span>
          </button>
        ))}
      </div>

      <h3>Cursor motion</h3>
      <div className="options two">
        {follows.map((c) => (
          <button key={c.id} className={"option" + (settings.follow === c.id ? " on" : "")} onClick={() => save({ follow: c.id })}>
            <b>{c.title}</b>
            <span>{c.text}</span>
          </button>
        ))}
      </div>
    </>
  );
}

function Privacy({ onWipe }: { onWipe: () => void }) {
  const [sure, setSure] = useState(false);
  return (
    <>
      <h1>Privacy</h1>
      <p className="lede left">Exactly what leaves your computer, and when.</p>
      <ul className="facts">
        <li>
          <b>When you hold the hotkey:</b> a screenshot of your main screen and your voice recording are sent to Iris to
          answer you.
        </li>
        <li>
          <b>With each question:</b> the profile you set up (what you do, your level, your tools).
        </li>
        <li>
          <b>Never in the background.</b> Nothing is captured while you're not asking.
        </li>
      </ul>
      <h3>Your data on this computer</h3>
      {sure ? (
        <div className="row left">
          <button className="btn danger" onClick={onWipe}>
            Yes, delete everything
          </button>
          <button className="btn ghost" onClick={() => setSure(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <button className="btn ghost" onClick={() => setSure(true)}>
          Delete my account and settings
        </button>
      )}
    </>
  );
}

function AccountTab({ account, onLogOut }: { account: Account | null; onLogOut: () => void }) {
  return (
    <>
      <h1>Account</h1>
      <div className="card">
        <p>
          <b>{account?.name}</b>
        </p>
        <p className="muted">{account?.email}</p>
      </div>
      <div className="row left">
        <button className="btn ghost" onClick={onLogOut}>
          Log out
        </button>
        <button className="btn ghost" onClick={() => invoke("quit_app")}>
          Quit Iris
        </button>
      </div>
    </>
  );
}