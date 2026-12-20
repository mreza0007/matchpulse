import UiIcon from "./UiIcon.jsx";

export default function AppHeader({ telegramUser, onProfileOpen, onSearch, onToggleLanguage, langButton, lang }) {
  const fa = lang === "fa";
  return <header className="mp-mast" dir="ltr">
    <strong><svg viewBox="0 0 42 32" width="38" height="32" aria-hidden="true">
      <path d="M1 22h7L16 4h6l1 14 8-14h10L29 29h-6l8-16-9 16h-5l-1-14-6 13H1z" fill="currentColor"/>
    </svg>Match<span>Pulse</span></strong>
    <div>
      <button type="button" onClick={onToggleLanguage}>{langButton}</button>
      <button type="button" onClick={onSearch} aria-label={fa ? "جست‌وجو" : "Search"}><UiIcon name="search"/></button>
      <button type="button" onClick={onProfileOpen} aria-label={fa ? "پروفایل" : "Profile"}>
        <span className="mp-person">{telegramUser?.photo_url ? <img src={telegramUser.photo_url} alt=""/> :
          telegramUser?.first_name?.slice(0,1) || <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" width="19"><circle cx="12" cy="8" r="4"/><path d="M4 21a8 7 0 0 1 16 0"/></svg>}</span>
      </button>
    </div>
  </header>;
}
