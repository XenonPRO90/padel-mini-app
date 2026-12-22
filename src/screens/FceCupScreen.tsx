import { useState } from 'react';
import { useMe } from '../api/me';
import { useSetMyFceEmail, useFceStandings, useMyVouchers,
         type FceStandingRow, type FceVoucher, FCE_QUARTER } from '../api/fce';
import { FceBadge } from '../components/FceBadge';
import { FCE, FCE_ART } from '../lib/fceBrand';
import { useT } from '../lib/i18n';

// Кубок FCE — the sponsor's programme inside the club app.
//
// This page is the sponsor's own ground, drawn from FCE's brand book in Figma:
// cool near-white with the book's soft waves, Inter, navy text, FCE Blue for
// actions and key numbers, white rounded cards and the glass mark. The rest of
// the app stays on the club's paper; the strip above the tab bar is the door.

const S = {
  eyebrow: {
    fontFamily: FCE.font, fontSize: 11, fontWeight: 600, letterSpacing: '0.12em',
    textTransform: 'uppercase' as const, color: FCE.blue,
  },
  h1: { fontFamily: FCE.font, fontSize: 30, fontWeight: 700, color: FCE.navy, lineHeight: 1.1 },
  h3: { fontFamily: FCE.font, fontSize: 16, fontWeight: 700, color: FCE.navy, lineHeight: 1.3 },
  body: { fontFamily: FCE.font, fontSize: 14, color: FCE.navy, lineHeight: 1.5 },
  muted: { fontFamily: FCE.font, fontSize: 12.5, color: FCE.gray, lineHeight: 1.45 },
};

/** The book's short blue rule under a heading. */
function Rule() {
  return <div style={{ width: 32, height: 4, borderRadius: 4, background: FCE.blue }} />;
}

function openSignup(url?: string | null) {
  if (!url) return;
  const tg = window.Telegram?.WebApp;
  if (tg?.openLink) tg.openLink(url);
  else window.open(url, '_blank', 'noopener');
}

export function FceCupScreen({ onBack }: { onBack: () => void }) {
  const t = useT();
  const { data: me } = useMe();
  const save = useSetMyFceEmail();
  const { data: standings } = useFceStandings();
  const { data: vouchers } = useMyVouchers();
  const player = me?.player ?? null;
  const verified = !!player?.fce_verified;
  const [email, setEmail] = useState(player?.fce_email ?? '');
  const [err, setErr] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  // what the server holds; the save's own answer covers the gap before /me refetches
  const declared = (save.data ? save.data.email : player?.fce_email) ?? null;

  const submit = async () => {
    setErr(null);
    try {
      await save.mutateAsync(email.trim() || null);
      setEditing(false);
    } catch (e) {
      setErr((e as Error).message.replace(/^API \d+: /, '') || t('common.error'));
    }
  };

  return (
    <div style={{
      display: 'flex', flexDirection: 'column', height: '100%', overflow: 'auto',
      background: FCE.ground, fontFamily: FCE.font,
    }}>
      {/* hero: the book's wave ground with the glass mark */}
      <div style={{
        position: 'relative', flexShrink: 0, padding: '14px 20px 28px',
        backgroundImage: `url(${FCE_ART.wave})`, backgroundSize: 'cover',
        backgroundPosition: 'center bottom', overflow: 'hidden',
      }}>
        <img src={FCE_ART.logoGlass} alt="" aria-hidden style={{
          position: 'absolute', right: -14, top: 26, width: 150, height: 'auto',
          opacity: 0.95, pointerEvents: 'none',
        }} />
        <button onClick={onBack} style={{
          position: 'relative', background: 'transparent', border: 'none', padding: 0,
          cursor: 'pointer', color: FCE.navy, fontFamily: FCE.font, fontSize: 14, fontWeight: 500,
        }}>← {t('common.back')}</button>
        <div style={{ position: 'relative', marginTop: 28, maxWidth: 230 }}>
          <div style={S.eyebrow}>Padel Masters × FCE</div>
          <div style={{ ...S.h1, marginTop: 8 }}>Кубок FCE</div>
          <div style={{ marginTop: 12 }}><Rule /></div>
          <div style={{ ...S.body, color: FCE.gray, marginTop: 12 }}>
            Бесплатные игры за победы, три iPhone 18 Pro за прорыв в рейтинге
            и фирменная форма.
          </div>
        </div>
      </div>

      <div style={{ padding: '0 16px 32px', display: 'flex', flexDirection: 'column', gap: 16 }}>
        {verified ? (
          <div style={{ ...FCE.card, padding: 16, display: 'flex', gap: 12, alignItems: 'center' }}>
            <img src={FCE_ART.shieldWallet} alt="" aria-hidden style={{
              width: 72, height: 60, objectFit: 'cover', borderRadius: 12, flexShrink: 0,
            }} />
            <div style={{ minWidth: 0 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <FceBadge height={10} />
                <span style={{ ...S.eyebrow, fontSize: 10.5 }}>Участвуешь</span>
              </div>
              <div style={{ ...S.body, marginTop: 6 }}>
                Регистрация подтверждена: ты в зачёте, и у тебя $1 000 обмена
                без комиссии в FCE.
              </div>
              {player?.fce_email && (
                <div style={{ ...S.muted, marginTop: 4 }}>{player.fce_email}</div>
              )}
            </div>
          </div>
        ) : (
          <div style={{ ...FCE.card, padding: 16 }}>
            <div style={{ display: 'flex', gap: 12, alignItems: 'center' }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={S.eyebrow}>Как участвовать</div>
                <div style={{ ...S.h3, marginTop: 6 }}>
                  Зарегистрируйся в FCE по кнопке ниже и пройди верификацию
                </div>
              </div>
              <img src={FCE_ART.kyc} alt="" aria-hidden style={{
                width: 76, height: 'auto', flexShrink: 0,
              }} />
            </div>
            {/* The link carries FCE's promo, so registering through it is
                what makes the $1 000 appear. Opened outside Telegram: it is
                an exchange sign-up with KYC, not a mini-app page. */}
            <button
              onClick={() => openSignup(standings?.signup_url)}
              disabled={!standings?.signup_url}
              style={{
                marginTop: 14, width: '100%', padding: '14px 16px', borderRadius: 12,
                border: 'none', background: FCE.blue, color: FCE.white, cursor: 'pointer',
                fontFamily: FCE.font, fontSize: 15, fontWeight: 600,
                boxShadow: '0 6px 16px rgba(36, 104, 255, 0.28)',
              }}
            >Зарегистрироваться в FCE</button>
            <div style={{ ...S.muted, marginTop: 8, textAlign: 'center' }}>
              По этой ссылке начисляется $1 000 обмена без комиссии
            </div>

            <div style={{ height: 1, background: FCE.line, margin: '16px 0' }} />

            {declared && !editing ? (
              /* the address is in: say so plainly, so "Сохранить" never looks
                 like it did nothing (Liza, 2026-12-22) */
              <div style={{
                padding: 14, borderRadius: 12, background: FCE.ice,
                border: `1px solid ${FCE.line}`,
              }}>
                <div style={{ ...S.body, fontWeight: 600 }}>✓ Спасибо, почта получена</div>
                <div style={{ ...S.body, marginTop: 6, fontSize: 13.5 }}>
                  Как только увидим твою регистрацию и пройденную верификацию
                  в FCE, включим тебя в зачёт — здесь появится отметка
                  «Участвуешь».
                </div>
                <div style={{
                  marginTop: 10, display: 'flex', alignItems: 'center', gap: 8,
                  justifyContent: 'space-between',
                }}>
                  <span style={{ ...S.muted, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                    {declared}
                  </span>
                  <button
                    onClick={() => { setEmail(declared); setEditing(true); }}
                    style={{
                      background: 'transparent', border: 'none', padding: 0,
                      color: FCE.blue, fontFamily: FCE.font, fontSize: 13,
                      fontWeight: 600, cursor: 'pointer', flexShrink: 0,
                    }}
                  >Изменить</button>
                </div>
              </div>
            ) : (<>
            <div style={{ ...S.body, fontWeight: 600 }}>Уже зарегистрировался?</div>
            <div style={{ ...S.muted, marginTop: 2 }}>
              Впиши почту, на которую регистрировался, — по ней мы найдём тебя
              и включим в зачёт.
            </div>
            <div style={{ marginTop: 12, display: 'flex', gap: 8 }}>
              <input
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="почта, указанная в FCE"
                inputMode="email"
                autoCapitalize="off"
                autoCorrect="off"
                style={{
                  flex: 1, minWidth: 0, boxSizing: 'border-box', padding: '12px 14px',
                  borderRadius: 12, border: `1px solid ${FCE.line}`, background: FCE.ground,
                  fontFamily: FCE.font, fontSize: 14, color: FCE.navy, outline: 'none',
                }}
              />
              <button
                onClick={submit}
                disabled={save.isPending || !email.trim()}
                style={{
                  padding: '12px 16px', borderRadius: 12, border: 'none',
                  background: email.trim() ? FCE.navy : FCE.ice,
                  color: email.trim() ? FCE.white : FCE.gray,
                  fontFamily: FCE.font, fontSize: 14, fontWeight: 600,
                  cursor: email.trim() ? 'pointer' : 'default', flexShrink: 0,
                }}
              >{save.isPending ? '…' : 'Сохранить'}</button>
            </div>
            {err && <div style={{ ...S.muted, marginTop: 8, color: FCE.loss }}>{err}</div>}
            </>)}
            <div style={{ ...S.muted, marginTop: 10, fontSize: 12 }}>
              Почту видит только администрация клуба — в клубе она не показывается.
            </div>
          </div>
        )}

        <MyVouchers list={vouchers?.vouchers ?? []} />

        <div>
          <SectionHead title="Что можно выиграть" />
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <div style={{ display: 'flex', gap: 10 }}>
              <PrizeTile art={FCE_ART.iphone} head="3 × iPhone 18 Pro" sub="места 1–3" />
              <PrizeTile art={FCE_ART.kit} head="Форма FCE" sub="места 4–10" />
            </div>
            <Prize art={FCE_ART.thumbs} n="01" head="Бесплатная игра за победу">
              Занял 1-е место на турнире — следующую игру оплачивает FCE. В парных
              форматах награду получают оба партнёра.
            </Prize>
            <Prize art={FCE_ART.logoGlass} n="02" head="3 × iPhone 18 Pro за прорыв квартала">
              Побеждает не сила, а рост: считается средний прирост рейтинга за турнир.
              Места 1–3 — iPhone, места 4–10 — фирменная форма FCE.
            </Prize>
            <Prize art={FCE_ART.shieldWallet} n="03" head="Кто допущен">
              Минимум 10 турниров за квартал и не меньше 3 турниров до его начала.
              Квартал идёт {FCE_QUARTER.label}.
            </Prize>
          </div>
        </div>

        <Standings data={standings} myId={player?.id ?? null} />
      </div>
    </div>
  );
}

function SectionHead({ title }: { title: string }) {
  return (
    <div style={{ marginBottom: 12, padding: '0 4px' }}>
      <div style={S.eyebrow}>{title}</div>
    </div>
  );
}

function PrizeTile({ art, head, sub }: { art: string; head: string; sub: string }) {
  return (
    <div style={{ ...FCE.card, flex: 1, minWidth: 0, padding: '8px 8px 14px', textAlign: 'center' }}>
      <img src={art} alt="" aria-hidden style={{
        width: '100%', aspectRatio: '1 / 1', objectFit: 'cover', borderRadius: 12, display: 'block',
      }} />
      <div style={{ ...S.h3, fontSize: 14.5, marginTop: 8 }}>{head}</div>
      <div style={{ fontFamily: FCE.font, fontSize: 12, fontWeight: 600, color: FCE.blue, marginTop: 2 }}>
        {sub}
      </div>
    </div>
  );
}

function Prize({ art, n, head, children }: {
  art: string; n: string; head: string; children: React.ReactNode;
}) {
  return (
    <div style={{ ...FCE.card, padding: 14, display: 'flex', gap: 14 }}>
      <div style={{
        width: 56, height: 56, borderRadius: 14, background: FCE.ice, flexShrink: 0,
        overflow: 'hidden', display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}>
        <img src={art} alt="" aria-hidden style={{ width: '100%', height: '100%', objectFit: 'cover' }} />
      </div>
      <div style={{ minWidth: 0 }}>
        <div style={{ fontFamily: FCE.font, fontSize: 13, fontWeight: 700, color: FCE.blue }}>{n}</div>
        <div style={{ ...S.h3, fontSize: 15, marginTop: 2 }}>{head}</div>
        <div style={{ ...S.muted, fontSize: 13, marginTop: 4 }}>{children}</div>
      </div>
    </div>
  );
}


function Standings({ data, myId }: {
  data: ReturnType<typeof useFceStandings>['data']; myId: number | null;
}) {
  if (!data?.quarter) {
    return (
      <div style={{
        ...FCE.card, boxShadow: 'none', border: `1px dashed ${FCE.blue}55`,
        background: 'transparent', padding: 16, textAlign: 'center', ...S.muted, fontSize: 13.5,
      }}>
        Таблица «Прорыв квартала» появится здесь со стартом квартала.
      </div>
    );
  }
  const need = data.min_tournaments ?? 10;
  const rows = data.rows;
  const ranked = rows.filter((r) => r.place !== null);
  const mine = myId ? rows.find((r) => r.player_id === myId) : undefined;

  return (
    <div>
      <SectionHead title="Прорыв квартала" />

      {/* Your own standing first: for most people the table is someone else's
          race, while "4 of 10 played" is the thing they can act on. */}
      {mine && (
        <div style={{
          ...FCE.card, background: FCE.navy, border: 'none', padding: 16, marginBottom: 10,
          boxShadow: '0 8px 24px rgba(7, 27, 83, 0.25)',
        }}>
          {mine.eligible ? (
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 12 }}>
              <div style={{ fontFamily: FCE.font, fontSize: 34, fontWeight: 700, color: FCE.white, lineHeight: 1 }}>
                {mine.place}
              </div>
              <div style={{ fontFamily: FCE.font, fontSize: 14, color: '#C9D6F5', lineHeight: 1.45 }}>
                место · <b style={{ color: FCE.sky }}>{fmtRate(mine.rate)}</b> за турнир,
                сыграно {mine.played}
              </div>
            </div>
          ) : (
            <>
              <div style={{ fontFamily: FCE.font, fontSize: 14, color: '#C9D6F5', lineHeight: 1.45 }}>
                Сыграно <b style={{ color: FCE.white }}>{mine.played} из {need}</b> турниров —
                пока мало для зачёта.
              </div>
              <div style={{
                marginTop: 10, height: 6, borderRadius: 999, background: 'rgba(255,255,255,0.14)',
                overflow: 'hidden',
              }}>
                <div style={{
                  width: `${Math.min(100, (mine.played / need) * 100)}%`, height: '100%',
                  background: `linear-gradient(90deg, ${FCE.blue}, ${FCE.sky})`, borderRadius: 999,
                }} />
              </div>
            </>
          )}
        </div>
      )}

      <div style={{ ...FCE.card, overflow: 'hidden' }}>
        {ranked.length > 0 && (
          <div style={{
            padding: '9px 14px', background: FCE.ice,
            fontFamily: FCE.font, fontSize: 11, fontWeight: 600,
            letterSpacing: '0.06em', color: FCE.blue,
          }}>Призовая зона · 1–3 iPhone · 4–10 форма</div>
        )}
        {ranked.length === 0 && (
          <div style={{ padding: 16, ...S.muted, fontSize: 13.5 }}>
            Пока никто не набрал {need} турниров — таблица заполнится по ходу квартала.
          </div>
        )}
        {ranked.map((r, i) => (
          <Row
            key={r.player_id}
            r={r}
            mine={r.player_id === myId}
            first={i === 0}
            lastPrize={!!r.prize && !ranked[i + 1]?.prize}
          />
        ))}
      </div>

      <div style={{ ...S.muted, fontSize: 12, marginTop: 10, padding: '0 4px' }}>
        Считается средний прирост рейтинга за турнир. Места 1–3 — iPhone 18 Pro,
        места 4–10 — форма FCE. Допуск: {need} турниров за квартал и 3 до его начала.
      </div>
    </div>
  );
}

function fmtRate(v: number) {
  return `${v >= 0 ? '+' : ''}${v.toFixed(4)}`;
}

function Row({ r, mine, first, lastPrize }: {
  r: FceStandingRow; mine: boolean; first: boolean; lastPrize: boolean;
}) {
  const prize = r.prize === 'iphone' ? 'iPhone' : r.prize === 'kit' ? 'форма' : '';
  // The prize zone has to be visible at a glance: the three iPhone places get
  // a solid blue disc, the seven kit places a tinted one, everyone below a
  // plain number — and a rule closes the zone so you can see where it ends.
  const disc = r.prize === 'iphone'
    ? { background: FCE.blue, color: FCE.white }
    : r.prize === 'kit'
      ? { background: FCE.ice, color: FCE.blue }
      : { background: 'transparent', color: FCE.gray };
  return (
    <div style={{
      display: 'flex', alignItems: 'center', gap: 12, padding: '10px 14px',
      borderTop: first ? 'none' : `1px solid ${FCE.line}`,
      borderBottom: lastPrize ? `2px solid ${FCE.blue}40` : undefined,
      background: mine ? FCE.ice : 'transparent',
    }}>
      <div style={{
        width: 26, height: 26, borderRadius: 999, flexShrink: 0,
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        fontFamily: FCE.font, fontSize: 12.5, fontWeight: 700, ...disc,
      }}>{r.place}</div>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{
          fontFamily: FCE.font, fontSize: 14.5, color: FCE.navy, fontWeight: mine ? 700 : 500,
          whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis',
        }}>{r.name}</div>
        <div style={{ fontFamily: FCE.font, fontSize: 11.5, color: FCE.gray, marginTop: 1 }}>
          {r.level} · {r.played} турн.
          {prize && <span style={{ color: FCE.blue, fontWeight: 600 }}> · {prize}</span>}
          {!prize && !r.fce_verified && r.place !== null && r.place <= 12 && (
            <span style={{ color: FCE.loss }}> · без регистрации приз уходит дальше</span>
          )}
        </div>
      </div>
      <div style={{
        fontFamily: FCE.font, fontSize: 13, fontWeight: 700,
        color: r.rate >= 0 ? FCE.blue : FCE.loss, fontVariantNumeric: 'tabular-nums',
      }}>{fmtRate(r.rate)}</div>
    </div>
  );
}


function MyVouchers({ list }: { list: FceVoucher[] }) {
  const live = list.filter((v) => v.state === 'active' || v.state === 'locked');
  if (live.length === 0) return null;
  const active = live.filter((v) => v.state === 'active').length;
  const locked = live.length - active;
  return (
    <div style={{ ...FCE.card, padding: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 14 }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={S.eyebrow}>Мои бесплатные игры</div>
          <div style={{
            marginTop: 4, fontFamily: FCE.font, fontSize: 34, fontWeight: 700, lineHeight: 1.1,
            color: active ? FCE.blue : FCE.gray,
          }}>{live.length}</div>
        </div>
        <img src={FCE_ART.thumbs} alt="" aria-hidden style={{
          width: 60, height: 60, borderRadius: 14, objectFit: 'cover', flexShrink: 0,
        }} />
      </div>
      <div style={{ ...S.muted, fontSize: 13, marginTop: 6 }}>
        {locked > 0
          ? `${locked} из них откроется после регистрации в FCE. Оплату игры подтверждает организатор.`
          : 'Скажи организатору перед игрой — он спишет её с твоего счёта.'}
      </div>
      <div style={{ marginTop: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
        {live.slice(0, 5).map((v) => (
          <div key={v.id} style={{
            display: 'flex', alignItems: 'center', gap: 10,
            fontFamily: FCE.font, fontSize: 13, color: FCE.navy,
          }}>
            <span style={{
              width: 8, height: 8, borderRadius: 999, flexShrink: 0,
              background: v.state === 'active' ? FCE.blue : FCE.line,
            }} />
            <span style={{
              flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden',
              textOverflow: 'ellipsis', color: v.state === 'active' ? FCE.navy : FCE.gray,
            }}>{v.tournament ?? 'турнир'}</span>
            <span style={{ color: FCE.gray, fontSize: 12 }}>до {v.expires_at}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
