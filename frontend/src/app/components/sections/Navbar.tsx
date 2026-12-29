import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Leaf, Menu, X, Sun, Moon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useTheme } from "../../context/ThemeContext";
import { useAuth } from "../../context/AuthContext";

export function Navbar() {
  const [menuOpen, setMenuOpen] = useState(false);
  const navigate = useNavigate();
  const { t, i18n } = useTranslation();
  const { theme, toggleTheme } = useTheme();
  const { isAuthenticated, signOut } = useAuth();
  const isHindi = (i18n.resolvedLanguage ?? i18n.language).startsWith("hi");

  const navLinks = [
    { name: t("navbar.about"), href: "#about" },
    { name: t("navbar.features"), href: "#features" },
    { name: t("navbar.howItWorks"), href: "#how-it-works" },
  ];

  return (
    <>
      <nav
        className="site-nav fixed top-0 left-0 right-0 z-50 flex items-center justify-between py-3"
        style={{
          background: "var(--navbar-bg)",
          backdropFilter: "blur(12px)",
          borderBottom: "1px solid var(--border)",
        }}
      >
        <button
          type="button"
          onClick={() => navigate("/")}
          className="site-brand flex items-center gap-2"
          aria-label={t("navbar.brand")}
        >
          <div
            className="site-brand__mark rounded-full flex items-center justify-center"
            style={{ background: "var(--primary)" }}
          >
            <Leaf size={16} color="var(--primary-foreground)" />
          </div>
          <span
            className="site-brand__name"
            style={{
              fontFamily: "'Playfair Display', serif",
              fontWeight: 600,
              color: "var(--primary)",
            }}
          >
            {t("navbar.brand")}
          </span>
        </button>

        <div className="site-nav__links hidden md:flex items-center gap-8">
          {navLinks.map((item) => (
            <a
              key={item.name}
              href={item.href}
              className="text-[var(--muted-foreground)] text-sm font-medium hover:text-[var(--primary)] transition-colors"
            >
              {item.name}
            </a>
          ))}
        </div>

        <div className="flex items-center gap-3 ml-auto md:ml-0">
          {!isAuthenticated ? (
            <button
              className="site-nav__action hidden md:block text-[var(--primary)] text-sm font-medium px-4 py-2 border-[1.5px] border-[var(--primary)] rounded-[var(--radius)] hover:bg-[var(--secondary)] transition-colors"
              onClick={() => navigate("/login")}
            >
              {t("navbar.signIn")}
            </button>
          ) : (
            <button
              className="site-nav__action hidden md:block text-[var(--primary)] text-sm font-medium px-4 py-2 border-[1.5px] border-[var(--primary)] rounded-[var(--radius)] hover:bg-[var(--secondary)] transition-colors"
              onClick={signOut}
            >
              {t("navbar.logout")}
            </button>
          )}
          <button

            onClick={() => navigate("/chat")}
            className="site-nav__action bg-[var(--primary)] text-[var(--primary-foreground)] text-sm font-medium px-4 py-2 rounded-[var(--radius)] hover:opacity-90 transition-opacity"
          >
            {t("navbar.getStarted")}
          </button>
          {/* Theme Toggle */}
          <button
            onClick={toggleTheme}
            className="hidden md:flex text-[var(--primary)] p-2 border-[1.5px] border-[var(--primary)] rounded-[var(--radius)] hover:bg-[var(--secondary)] transition-colors items-center justify-center"
            aria-label="Toggle Theme"
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
          </button>
          {/* Language Toggle */}
          <button
            onClick={() => i18n.changeLanguage(isHindi ? "en" : "hi")}
            className="site-nav__action hidden md:block text-[var(--primary)] text-sm font-medium px-3 py-2 border-[1.5px] border-[var(--primary)] rounded-[var(--radius)] hover:bg-[var(--secondary)] transition-colors"
            aria-label={t("navbar.languageToggle")}
          >
            {isHindi ? "English" : "हिन्दी"}
          </button>
          <button
            className="md:hidden ml-1"
            onClick={() => setMenuOpen(!menuOpen)}
            style={{ color: "var(--foreground)" }}
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
          >
            {menuOpen ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </nav>


      {/* Mobile menu */}
      {menuOpen && (
        <div
          id="mobile-navigation"
          className="site-mobile-menu fixed left-0 right-0 z-40 flex flex-col gap-4 px-6 py-6"
          style={{ background: "var(--background)", borderBottom: "1px solid var(--border)" }}
        >
          {navLinks.map((item) => (
            <a
              key={item.name}
              href={item.href}
              className="text-[var(--foreground)] font-medium"
              onClick={() => setMenuOpen(false)}
            >
              {item.name}
            </a>
          ))}
          {!isAuthenticated ? (
            <button
              className="w-full py-3 border border-[var(--primary)] text-[var(--primary)] rounded-[var(--radius)] font-medium"
              onClick={() => { navigate("/login"); setMenuOpen(false); }}
            >
              {t("navbar.signIn")}
            </button>
          ) : (
            <button
              className="w-full py-3 border border-[var(--primary)] text-[var(--primary)] rounded-[var(--radius)] font-medium"
              onClick={() => {
                signOut();
                setMenuOpen(false);
              }}
            >
              {t("navbar.logout")}
            </button>
          )}
          <button
            className="site-nav__action w-full bg-[var(--primary)] text-[var(--primary-foreground)] font-medium py-3 rounded-[var(--radius)]"
            onClick={() => { navigate("/chat"); setMenuOpen(false); }}
          >
            {t("navbar.getStarted")}
          </button>
          <button
            onClick={() => { i18n.changeLanguage(isHindi ? "en" : "hi"); setMenuOpen(false); }}
            className="w-full py-3 border border-[var(--primary)] text-[var(--primary)] rounded-[var(--radius)] font-medium"
          >
            {isHindi ? "English" : "हिन्दी"}
          </button>
          <button
            onClick={() => { toggleTheme(); setMenuOpen(false); }}
            className="w-full flex items-center justify-center gap-2 py-3 border border-[var(--primary)] text-[var(--primary)] rounded-[var(--radius)] font-medium"
          >
            {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
            {theme === "dark" ? "Light Mode" : "Dark Mode"}
          </button>
        </div>
      )}

    </>
  );
}