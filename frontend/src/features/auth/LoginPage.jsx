import { useState } from 'react';
import { ArrowRight, CircleCheck, Eye, EyeOff, Layers3, ScanLine, Ticket } from 'lucide-react';
import { Brand, Button, Notice } from '../../components/ui.jsx';
import { useAuth } from './AuthProvider.jsx';

export default function LoginPage() {
  const { signIn } = useAuth();
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  const [showPassword, setShowPassword] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setError('');
    setPending(true);
    try {
      await signIn({ email: fields.get('email').trim(), password: fields.get('password') });
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending(false);
    }
  }

  const PasswordIcon = showPassword ? EyeOff : Eye;
  return (
    <main className="login-layout">
      <section className="login-panel" aria-labelledby="login-title">
        <Brand />
        <div className="login-form-wrap">
          <h1 id="login-title">Sign in to ResolveIQ</h1>
          <p className="login-description">Use your service desk account to continue.</p>
          <form className="login-form" aria-busy={pending} onSubmit={handleSubmit}>
            {error && <Notice>{error}</Notice>}
            <div className="field">
              <label htmlFor="email">Work email</label>
              <input id="email" name="email" type="email" autoComplete="username" placeholder="you@company.com" required maxLength={254} />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <div className="password-field">
                <input id="password" name="password" type={showPassword ? 'text' : 'password'} autoComplete="current-password"
                  placeholder="Enter your password" required maxLength={128} />
                <button type="button" className="icon-button password-toggle" aria-label={showPassword ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPassword(!showPassword)}><PasswordIcon size={18} /></button>
              </div>
            </div>
            <Button type="submit" disabled={pending} className="login-submit">
              {pending ? 'Signing in…' : 'Sign in'}{!pending && <ArrowRight aria-hidden="true" size={18} />}
            </Button>
          </form>
        </div>
        <p className="login-footnote">Need access? Contact your service desk administrator.</p>
      </section>
      <section className="login-visual" aria-labelledby="product-title">
        <div className="workflow-art" aria-hidden="true">
          <div className="workflow-ring workflow-ring-outer" />
          <div className="workflow-ring workflow-ring-mid" />
          <div className="workflow-ring workflow-ring-inner" />
          <div className="workflow-node node-ticket"><Ticket size={27} strokeWidth={1.6} /></div>
          <div className="workflow-node node-scan"><ScanLine size={27} strokeWidth={1.6} /></div>
          <div className="workflow-node node-check"><CircleCheck size={27} strokeWidth={1.6} /></div>
          <div className="workflow-center"><Layers3 size={62} strokeWidth={1.25} /></div>
        </div>
        <div className="login-product">
          <h2 id="product-title">IT ticket workspace</h2>
          <p>Submit requests, review evidence, and track resolutions in one place.</p>
        </div>
      </section>
    </main>
  );
}
