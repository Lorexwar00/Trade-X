/** Strict bounded normalized CSV; decimal/timestamp text remains unchanged. */
export const QUANT_COLUMNS={bars:['symbol','start','end','open','high','low','close','volume'],quotes:['symbol','t','bid','bid_size','ask','ask_size'],trades:['symbol','t','price','size','trade_id']} as const;
export type CsvRow=Record<string,string|null>;
export function normalizedCsv(input:string,columns:readonly string[],nullable:readonly string[],limit:number,delimiter=','):CsvRow[]{
 if(![',',';','\t'].includes(delimiter)||new TextEncoder().encode(input).length>1_000_000||input.includes('\0'))throw new Error('CSV oltre limite o separatore non valido.');
 const text=input.replace(/^\uFEFF/,''),table:string[][]=[];let row:string[]=[],cell='',quoted=false,closed=false;
 function column(){if(cell.length>4096)throw new Error('Campo CSV troppo lungo.');row.push(cell.trim());cell='';closed=false;}
 function line(){column();if(row.length!==1||row[0]!==''){if(table.length>=limit+1||row.length>columns.length)throw new Error('Righe o colonne CSV oltre limite.');table.push(row);}row=[];}
 for(let i=0;i<text.length;i++){const ch=text[i];if(quoted){if(ch==='"'){if(text[i+1]==='"'){cell+='"';i++;}else{quoted=false;closed=true;}}else cell+=ch;continue;}if(ch==='"'){if(cell||closed)throw new Error('Virgolette CSV non valide.');quoted=true;continue;}if(ch===delimiter){column();continue;}if(ch==='\r'||ch==='\n'){if(ch==='\r'&&text[i+1]==='\n')i++;line();continue;}if(closed)throw new Error('CSV testo dopo campo chiuso.');cell+=ch;}
 if(quoted)throw new Error('Campo CSV non chiuso.');if(row.length||cell||closed)line();const header=table.shift();if(!header||header.length!==columns.length||new Set(header).size!==header.length||!columns.every(k=>header.includes(k)))throw new Error(`Intestazioni esatte richieste: ${columns.join(', ')}`);
 return table.map((r,i)=>{if(r.length!==header.length)throw new Error(`Riga ${i+2}, numero colonne non valido.`);return Object.fromEntries(header.map((k,j)=>{if(!r[j]&&!nullable.includes(k))throw new Error(`Riga ${i+2}, campo ${k} mancante.`);return [k,r[j]||null];}));});
}
