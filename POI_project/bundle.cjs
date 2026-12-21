const fs=require('node:fs');process.chdir(__dirname);
const load=name=>JSON.parse(fs.readFileSync('data/'+name+'.json','utf8'));
const data=JSON.stringify({places:load('places_plus'),routes:load('routes'),bg:load('context')}).replaceAll('<','\\u003c');
fs.writeFileSync('demo.html',fs.readFileSync('template.html','utf8').replace('/*ENGINE*/',()=>fs.readFileSync('poi.js','utf8')).replace('/*DATA*/',()=>data));

