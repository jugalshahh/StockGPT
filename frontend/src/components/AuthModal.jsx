import React, { useState, useEffect } from 'react';
import {
  User,
  Lock,
  Eye,
  EyeOff,
  CheckCircle,
  AlertCircle,
  ArrowRight,
  TrendingUp,
  Sparkles,
  Zap,
  ShieldCheck
} from 'lucide-react';
import { apiFetch, getToken, loadStoredUser } from '../api';

export default function AuthModal({
  isOpen,
  onAuthSuccess,
  guestUsernameToConvert = null,
  onClose = null
}) {
  const [tab, setTab] = useState(guestUsernameToConvert ? 'convert' : 'login'); // 'login' | 'signup' | 'convert'
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [initialBalance, setInitialBalance] = useState(1000000);
  const [loading, setLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [usernameAvailable, setUsernameAvailable] = useState(null); // true, false, or null
  const [checkingUsername, setCheckingUsername] = useState(false);
  // Server reports whether accounts survive restarts (false = SQLite on Render's throwaway disk)
  const [storageTemporary, setStorageTemporary] = useState(false);
  useEffect(() => {
    if (!isOpen) return;
    apiFetch('/api/health', { auth: false, timeoutMs: 60000 })
      .then((h) => setStorageTemporary(h?.persistent_storage === false))
      .catch(() => {});
  }, [isOpen]);

  // Debounced check username availability during sign up
  useEffect(() => {
    if (tab !== 'signup' && tab !== 'convert') {
      setUsernameAvailable(null);
      return;
    }

    const trimmed = username.trim();
    if (!trimmed || trimmed.length < 3) {
      setUsernameAvailable(null);
      return;
    }

    setCheckingUsername(true);
    const timer = setTimeout(async () => {
      try {
        const data = await apiFetch(`/api/auth/check-username?username=${encodeURIComponent(trimmed)}`, { auth: false });
        setUsernameAvailable(data.available);
        if (!data.available) {
          setErrorMsg(data.message || 'Username already registered');
        } else {
          setErrorMsg('');
        }
      } catch (e) {
        console.error(e);
      } finally {
        setCheckingUsername(false);
      }
    }, 400);

    return () => clearTimeout(timer);
  }, [username, tab]);

  if (!isOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setErrorMsg('');

    const cleanUsername = username.trim();
    if (!cleanUsername) {
      setErrorMsg('Please enter a username');
      return;
    }
    if (!password) {
      setErrorMsg('Please enter a password');
      return;
    }

    if (tab === 'signup' || tab === 'convert') {
      if (cleanUsername.length < 3) {
        setErrorMsg('Username must be at least 3 characters');
        return;
      }
      if (password.length < 6) {
        setErrorMsg('Password must be at least 6 characters');
        return;
      }
      if (password !== confirmPassword) {
        setErrorMsg('Passwords do not match');
        return;
      }
      if (usernameAvailable === false) {
        setErrorMsg('This username is already taken. Please choose another username.');
        return;
      }
    }

    setLoading(true);

    try {
      if (tab === 'login') {
        const data = await apiFetch('/api/auth/login', {
          method: 'POST', auth: false, body: { username: cleanUsername, password }
        });
        onAuthSuccess(data.user, false);
      } else if (tab === 'signup') {
        // If currently a guest, carry their trades over into the new account
        const current = loadStoredUser();
        const data = await apiFetch('/api/auth/signup', {
          method: 'POST',
          auth: false,
          body: {
            username: cleanUsername,
            password,
            initial_balance: initialBalance,
            guest_token: current?.is_guest ? current.token : undefined
          }
        });
        onAuthSuccess(data.user, false);
      } else if (tab === 'convert') {
        if (!getToken()) {
          setErrorMsg('Your guest session expired. Please sign up instead.');
          setTab('signup');
          return;
        }
        const data = await apiFetch('/api/auth/convert-guest', {
          method: 'POST', body: { new_username: cleanUsername, password }
        });
        onAuthSuccess(data.user, false);
      }
    } catch (err) {
      setErrorMsg(err.message || 'Something went wrong');
    } finally {
      setLoading(false);
    }
  };

  const handleContinueAsGuest = async () => {
    setLoading(true);
    setErrorMsg('');
    try {
      const data = await apiFetch('/api/auth/guest', {
        method: 'POST', auth: false, body: { initial_balance: initialBalance }
      });
      onAuthSuccess(data.user, true);
    } catch (err) {
      setErrorMsg(err.message || 'Could not start guest session');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/80 backdrop-blur-md z-50 flex items-center justify-center p-4">
      <div className="bg-dark-900 border border-slate-700/80 rounded-2xl w-full max-w-md shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-200">
        {/* Brand Banner */}
        <div className="p-6 bg-gradient-to-br from-blue-900/40 via-dark-900 to-dark-800 border-b border-slate-800 text-center relative">
          <div className="w-12 h-12 bg-blue-600/20 border border-blue-500/40 rounded-xl flex items-center justify-center mx-auto mb-3 text-blue-400 shadow-lg shadow-blue-900/30">
            <TrendingUp size={24} />
          </div>
          <h2 className="text-xl font-black tracking-tight text-white flex items-center justify-center gap-1.5 font-mono">
            STOCK<span className="text-blue-500">GPT</span>
            <span className="text-[10px] px-2 py-0.5 rounded-full bg-blue-500/10 text-blue-400 border border-blue-500/20 uppercase tracking-widest font-sans font-semibold">
              NSE PAPER
            </span>
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Real-time Indian Equity Trading Simulator with Official NSE Feeds
          </p>
        </div>

        {/* Tab Switcher */}
        {!guestUsernameToConvert && (
          <div className="grid grid-cols-2 p-1.5 bg-dark-950/60 border-b border-slate-800 text-xs font-semibold">
            <button
              type="button"
              onClick={() => {
                setTab('login');
                setErrorMsg('');
              }}
              className={`py-2 rounded-lg transition-all ${
                tab === 'login'
                  ? 'bg-blue-600 text-white shadow-md'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              Log In
            </button>
            <button
              type="button"
              onClick={() => {
                setTab('signup');
                setErrorMsg('');
              }}
              className={`py-2 rounded-lg transition-all ${
                tab === 'signup'
                  ? 'bg-blue-600 text-white shadow-md'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              Create Account (Sign Up)
            </button>
          </div>
        )}

        {/* Form Body */}
        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          {guestUsernameToConvert && (
            <div className="p-3 bg-blue-950/40 border border-blue-800/60 rounded-xl text-xs text-blue-300 flex items-start gap-2.5">
              <Sparkles size={16} className="text-blue-400 shrink-0 mt-0.5" />
              <div>
                <strong className="text-white block mb-0.5">Save Your Trading Progress</strong>
                Convert your current session trades, positions, and watchlists into a permanent account!
              </div>
            </div>
          )}

          {storageTemporary && (
            <div className="p-3 bg-amber-950/40 border border-amber-700/60 rounded-xl text-xs text-amber-200 flex items-start gap-2" role="status">
              <AlertCircle size={15} className="shrink-0 mt-0.5 text-amber-400" />
              <span>
                <strong className="text-amber-100">Temporary storage mode.</strong> This server isn't connected to a permanent
                database yet, so accounts and trades are erased whenever it restarts or updates. If your login stopped working,
                please sign up again.
              </span>
            </div>
          )}

          {errorMsg && (
            <div className="p-3 bg-rose-950/50 border border-rose-800/80 rounded-xl text-xs text-rose-300 flex items-start gap-2">
              <AlertCircle size={15} className="shrink-0 mt-0.5 text-rose-400" />
              <span>{errorMsg}</span>
            </div>
          )}

          {/* Username Input */}
          <div className="space-y-1.5">
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-300 flex items-center justify-between">
              <span>Username</span>
              {(tab === 'signup' || tab === 'convert') && username.trim().length >= 3 && (
                <span className="text-[10px] normal-case flex items-center gap-1 font-mono">
                  {checkingUsername ? (
                    <span className="text-slate-400">Checking...</span>
                  ) : usernameAvailable ? (
                    <span className="text-emerald-400 flex items-center gap-0.5">
                      <CheckCircle size={12} /> Available
                    </span>
                  ) : (
                    <span className="text-rose-400 flex items-center gap-0.5">
                      <AlertCircle size={12} /> Taken
                    </span>
                  )}
                </span>
              )}
            </label>
            <div className="relative">
              <User size={15} className="absolute left-3 top-3 text-slate-500 pointer-events-none" />
              <input
                type="text"
                required
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                placeholder="e.g. rahul_trader"
                className="w-full bg-dark-800 border border-slate-700 rounded-xl pl-9 pr-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors"
              />
            </div>
          </div>

          {/* Password Input */}
          <div className="space-y-1.5">
            <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
              Password
            </label>
            <div className="relative">
              <Lock size={15} className="absolute left-3 top-3 text-slate-500 pointer-events-none" />
              <input
                type={showPassword ? 'text' : 'password'}
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full bg-dark-800 border border-slate-700 rounded-xl pl-9 pr-10 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors font-mono"
              />
              <button
                type="button"
                onClick={() => setShowPassword(!showPassword)}
                className="absolute right-3 top-2.5 text-slate-500 hover:text-slate-300"
              >
                {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
              </button>
            </div>
          </div>

          {/* Confirm Password (only on Sign Up / Convert) */}
          {(tab === 'signup' || tab === 'convert') && (
            <div className="space-y-1.5">
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Confirm Password
              </label>
              <div className="relative">
                <Lock size={15} className="absolute left-3 top-3 text-slate-500 pointer-events-none" />
                <input
                  type={showPassword ? 'text' : 'password'}
                  required
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full bg-dark-800 border border-slate-700 rounded-xl pl-9 pr-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-blue-500 transition-colors font-mono"
                />
              </div>
            </div>
          )}

          {/* Starting Balance Selector (only on Sign Up) */}
          {tab === 'signup' && (
            <div className="space-y-1.5">
              <label className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Starting Virtual Capital
              </label>
              <div className="grid grid-cols-3 gap-2">
                {[
                  { label: '₹1 Lakh', val: 100000 },
                  { label: '₹10 Lakhs', val: 1000000 },
                  { label: '₹1 Crore', val: 10000000 }
                ].map((tier) => (
                  <button
                    key={tier.val}
                    type="button"
                    onClick={() => setInitialBalance(tier.val)}
                    className={`py-1.5 px-2 rounded-lg text-xs font-mono font-medium border transition-colors ${
                      initialBalance === tier.val
                        ? 'border-blue-500 bg-blue-600/20 text-blue-400'
                        : 'border-slate-800 bg-dark-800 text-slate-400 hover:text-white'
                    }`}
                  >
                    {tier.label}
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* Submit Button */}
          <button
            type="submit"
            disabled={loading}
            className="w-full mt-2 py-2.5 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white rounded-xl text-xs font-bold shadow-lg shadow-blue-900/30 flex items-center justify-center gap-1.5 transition-all"
          >
            {loading ? (
              'Processing...'
            ) : tab === 'login' ? (
              <>
                <span>Sign In</span> <ArrowRight size={14} />
              </>
            ) : tab === 'signup' ? (
              <>
                <span>Create Permanent Account</span> <ArrowRight size={14} />
              </>
            ) : (
              <>
                <span>Save & Create Account</span> <ArrowRight size={14} />
              </>
            )}
          </button>

          {/* Continue as Guest option (only on initial modal) */}
          {!guestUsernameToConvert && (
            <div className="pt-3 border-t border-slate-800 text-center">
              <button
                type="button"
                onClick={handleContinueAsGuest}
                disabled={loading}
                className="w-full py-2 bg-slate-800/60 hover:bg-slate-800 text-slate-300 hover:text-white rounded-xl text-xs font-semibold flex items-center justify-center gap-2 border border-slate-700/60 transition-colors"
              >
                <Zap size={14} className="text-amber-400" />
                <span>Continue as Guest (No login required)</span>
              </button>
              <p className="text-[10px] text-slate-500 mt-2">
                *Guest session: History stays saved if you refresh, but will reset once the browser is closed.
              </p>
            </div>
          )}

          {onClose && (
            <div className="text-center pt-1">
              <button
                type="button"
                onClick={onClose}
                className="text-xs text-slate-500 hover:text-slate-400"
              >
                Cancel
              </button>
            </div>
          )}
        </form>
      </div>
    </div>
  );
}
