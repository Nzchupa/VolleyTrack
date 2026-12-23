import type { Config } from 'tailwindcss'

// Colors map shadcn/ui semantic names onto the DESIGN.md tokens (tokens.css).
// Components must not hard-code hex values; they reference these variables.
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        border: 'var(--border)',
        input: 'var(--control-border)',
        ring: 'var(--focus)',
        background: 'var(--bg)',
        foreground: 'var(--text)',
        primary: {
          DEFAULT: 'var(--accent)',
          foreground: 'var(--on-accent)',
        },
        secondary: {
          DEFAULT: 'var(--surface-2)',
          foreground: 'var(--text)',
        },
        'accent-text': 'var(--accent-text)',
        warning: 'var(--warning)',
        destructive: {
          DEFAULT: 'var(--danger)',
          foreground: '#ffffff',
        },
        muted: {
          DEFAULT: 'var(--surface-2)',
          foreground: 'var(--text-muted)',
        },
        accent: {
          DEFAULT: 'var(--surface-2)',
          foreground: 'var(--text)',
        },
        popover: {
          DEFAULT: 'var(--surface)',
          foreground: 'var(--text)',
        },
        card: {
          DEFAULT: 'var(--surface)',
          foreground: 'var(--text)',
        },
      },
      fontFamily: {
        display: ["'Roboto Condensed Variable'", "'Inter Variable'", 'system-ui', 'sans-serif'],
      },
      borderRadius: {
        lg: '10px',
        md: '8px',
        sm: '8px',
      },
    },
  },
  plugins: [],
} satisfies Config
