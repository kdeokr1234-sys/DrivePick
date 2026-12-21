const http=require('node:http'),fs=require('node:fs'),recommend=require('./parking.js')(require('./data/places_plus.json'),require('./data/parking.json'),require('./data/forecast.json'));
const server=http.createServer(async(req,res)=>{
 const send=(status,data)=>{res.writeHead(status,{'Content-Type':'application/json; charset=utf-8'});res.end(JSON.stringify(data))};
 if(req.method==='GET'&&req.url==='/'){res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'});return fs.createReadStream(__dirname+'/demo.html').pipe(res)}
 if(req.method!=='POST'||req.url!=='/api/poi')return send(404,{error:'POST /api/poi'});
 try{let body='';req.setEncoding('utf8');for await(const part of req){body+=part;if(body.length>750000)return send(413,{error:'payload too large'})}
 send(200,recommend(JSON.parse(body)))}catch(e){send(400,{error:e.message})}
});
if(require.main===module)server.listen(Number(process.env.PORT||8787),'127.0.0.1',()=>console.log('http://127.0.0.1:'+server.address().port));
module.exports=server;
