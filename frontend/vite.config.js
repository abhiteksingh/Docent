import { cwd } from 'node:process'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ command, mode }) => {
  if (command === 'build') {
    const env = loadEnv(mode, cwd(), 'VITE_')
    const missing = ['VITE_SUPABASE_URL', 'VITE_SUPABASE_ANON_KEY'].filter(
      (name) => !env[name]?.trim(),
    )

    if (env.VITE_API_URL !== '' && !env.VITE_API_URL?.trim()) {
      missing.push('VITE_API_URL')
    }

    if (missing.length > 0) {
      throw new Error(`Missing required build settings: ${missing.join(', ')}`)
    }
  }

  return { plugins: [react(), tailwindcss()] }
})
