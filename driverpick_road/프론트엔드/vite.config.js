import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The preview has its own address, no environment file and no API proxy.
const securityHeaders = {
  'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'self'; form-action 'self'",
  'Referrer-Policy': 'strict-origin-when-cross-origin',
  'X-Content-Type-Options': 'nosniff'
}
export default defineConfig({
  plugins: [react()],
  envDir: false,
  envPrefix: 'DRIVEPICK_PREVIEW_',
  define: {
    'import.meta.env.DRIVEPICK_ISOLATED': JSON.stringify('true'),
    'import.meta.env.VITE_USE_BACKEND': JSON.stringify('false'),
    'import.meta.env.VITE_KAKAO_REST_KEY': JSON.stringify(''),
    'import.meta.env.VITE_KAKAO_JS_KEY': JSON.stringify('')
  },
  server: {host:'127.0.0.1',port:4187,strictPort:true,headers:securityHeaders},
  preview: {host:'127.0.0.1',port:4187,strictPort:true,headers:securityHeaders}
})

