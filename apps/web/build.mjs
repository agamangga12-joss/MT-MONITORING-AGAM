import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { dirname,join } from 'node:path'
const root=dirname(fileURLToPath(import.meta.url))
for (const [file,args] of [['typescript/bin/tsc',['-b']],['vite/bin/vite.js',['build']]]) {
 const result=spawnSync(process.execPath,[join(root,'node_modules',file),...args],{cwd:root,stdio:'inherit'})
 if(result.status!==0)process.exit(result.status||1)
}
