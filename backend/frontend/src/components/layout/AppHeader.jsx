import UiIcon from "./UiIcon.jsx";

export default function AppHeader({ telegramUser, onProfileOpen, onSearch, onToggleLanguage, langButton, lang }) {
  const fa = lang === "fa";
  return <header className="mp-mast" dir="ltr">
    <strong className="mp-wordmark" dir="ltr">
      <svg viewBox="0 0 34 34" aria-hidden="true">
        <path fill="currentColor" d="M17 1 32 6v10c0 8-7 14-15 17C9 30 2 24 2 16V6z"/>
        <path fill="none" stroke="#092237" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round"
          d="M6 18h4l4-9 4 15 4-11 2 5h4"/>
      </svg>
      <span>Match<span>Pulse</span></span>
    </strong>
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
