import zipfile,re,pandas as pd,os,sys
from pathlib import Path
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).resolve().parent.parent
D=Path(__file__).resolve().parent/'data'
def key(t):
 t=re.sub(r'^(?:\d{5}\s*)?서울(?:특별시|시)?\s*','',str(t).strip())
 m=re.match(r'([가-힣]+구)\s+([^ ,()]+(?:로|길|가))\s+(\d+(?:-\d+)?)(?![\d-])',t)
 return '|'.join(m.groups()) if m else ''
a=pd.read_csv(root/'서울시 관광 문화.csv',encoding='cp949').query("언어=='ko'").copy()
a['key']=a.신주소.map(key)
def coords():
 z=zipfile.ZipFile(next((root/'gg_east/raw').glob('*20260930.zip')))
 f=next(n for n in z.namelist() if '서울' in n)
 b=pd.read_csv(z.open(f),usecols=['도로명주소','경도','위도','건물관리번호'],dtype={'건물관리번호':str}).drop_duplicates()
 b['key']=b.도로명주소.map(key);b=b[b.key.isin(set(a.key)-{''})]
 return b.groupby('key').agg(lon=('경도','median'),lat=('위도','median'),buildings=('건물관리번호','nunique'),num=('경도','size')).reset_index()
if __name__=='__main__':
 m=a.merge(coords(),how='left',on='key');print(m.buildings.value_counts(dropna=False));print(m[m.buildings==1].상호명.tolist()[:50]);print(m[m.buildings==1].상호명.tolist()[50:])

