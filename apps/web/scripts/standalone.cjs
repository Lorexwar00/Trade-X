/* Scrive la stessa interfaccia del server come documento autonomo. Solo Node. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const src = path.resolve(__dirname, '../public/lab');
const dir = path.resolve(__dirname, '../build');
const read = (file) => fs.readFileSync(path.join(src, file), 'utf8');
const font = fs.readFileSync(path.join(src, 'inter.woff2')).toString('base64');
const css = read('lab.css').replace(/url\(["']?inter\.woff2["']?\)/, 'url(data:font/woff2;base64,' + font + ')');
const html = read('index.html')
  .replace('<link rel="stylesheet" href="lab.css">', () => '<style>' + css + '</style>')
  .replace(
    /<script src="([a-z-]+\.js)"><\/script>/g,
    (_, file) => '<script>\n' + read(file).replace(/<\/script/gi, '<\\/script') + '\n</script>'
  )
  .replace(
    '</body>',
    () => '<script type="text/plain" id="license-inter">' + read('inter.LICENSE') + '</script>\n</body>'
  );
if (!html.includes("data:font/woff2;base64,") || /<script src=|<link rel="stylesheet"/.test(html))
  throw Error('Controlla le dipendenze del file autonomo.');
fs.mkdirSync(dir, { recursive: true });
fs.writeFileSync(path.join(dir, 'Trade-X.html'), html);
console.log('Creato build/Trade-X.html');
