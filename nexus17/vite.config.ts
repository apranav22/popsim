import {defineConfig} from 'vite'
export default defineConfig(({mode}) => ({
  build: {outDir: 'build', rollupOptions: {input: ['index.html', 'graph.html']}},
  server: {host:'127.0.0.1', port:5187, strictPort:true, proxy:{'/api': mode === 'lab' ? 'http://127.0.0.1:8018' : 'http://127.0.0.1:8017'}}
}))
