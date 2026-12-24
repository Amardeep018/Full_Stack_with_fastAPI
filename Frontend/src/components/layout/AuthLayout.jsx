

import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";

function AuthLayout({ children }) {
  return (
    <main className="auth-shell">
      <div className="auth-card">
        <section className="auth-visual">
          <div className="visual-overlay" />

          <div className="visual-content">
            <div className="visual-brand">
              <CalendarDays size={24} />
              <span>WSEGVP</span>
            </div>

            <div className="visual-caption">
              <p className="visual-eyebrow">CELEBRATE EVERY MOMENT</p>

              <h1>
                The Art of
                <br />
                Beautiful Celebrations
              </h1>

              <p className="visual-description">
                Discover beautiful venues and trusted event partners.
                Bring every detail of your celebration together in one place.
              </p>

              <div className="visual-controls">
                <button type="button" aria-label="Previous image" disabled>
                  <ChevronLeft size={20} />
                </button>

                <div className="visual-dots" aria-label="Image 1 of 5">
                  <span className="active" />
                  <span />
                  <span />
                  <span />
                  <span />
                </div>

                <button type="button" aria-label="Next image" disabled>
                  <ChevronRight size={20} />
                </button>
              </div>
            </div>
          </div>
        </section>

        <section className="auth-panel">
          <div className="auth-brand">
            <span className="brand-symbol">
              <CalendarDays size={21} />
            </span>
            <span>WSEGVP</span>
          </div>

          <div className="auth-content">{children}</div>

          <p className="auth-footer">
            Wedding & Social Event Guest RSVP & Vendor Planner
          </p>
        </section>
      </div>
    </main>
  );
}

export default AuthLayout;
