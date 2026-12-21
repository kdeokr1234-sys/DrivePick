"""ITS 국가교통정보센터 5분 통행속도 zip → 동부권 링크 · 시간대별 평균 (서울 '~HH시' 컬럼과 같은 시간 단위)

사용:  python gg_east/scripts/its_speed_extract.py
  - gg_east/raw/ 안의 *_5Min.zip 중 아직 처리 안 된 것만 처리 (압축 해제 없이 스트리밍)
  - 결과: gg_east/raw/_speed/YYYYMMDD_hourly.csv  (date, hour, LINKID, spd, n)
  - 처리 끝난 zip은 지워도 됨 (결과 파일이 있으면 다시 처리하지 않음)

확인된 원본 특성 (20261204 기준)
  - 전국 1.8억 행/일, 동부권 1,287만 행 / 65,673 링크
  - 5분 슬롯 288개 중 196개만 존재 (매시 10~40분 일부 누락) → 시간 평균에는 지장 없음
  - 하루 종일 값이 1~3개뿐인 링크 6.9% (시군도 12%) → 추정값 가능성, 집계 단계에서 has_spd 제외 대상
"""
import os, glob, zipfile, time
import pandas as pd

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "raw")
IDS = set(pd.read_csv(os.path.join(BASE, "_nodelink", "east_link_ids.csv"))["LINK_ID"].astype("int64"))
OUT = os.path.join(BASE, "_speed"); os.makedirs(OUT, exist_ok=True)
DT = {"CREATDE": "int32", "CREATHM": "int16", "LINKID": "int64",
      "ROADINSTTCD": "str", "PASNGSPED": "float32", "PASNGTIME": "float32"}

def extract(zpath):
    day = os.path.basename(zpath).split("_")[0]
    dst = os.path.join(OUT, f"{day}_hourly.csv")
    if os.path.exists(dst):
        return
    t0 = time.time(); parts = []
    with zipfile.ZipFile(zpath) as z, z.open(z.infolist()[0]) as f:
        for ch in pd.read_csv(f, chunksize=2_000_000, encoding="utf-8-sig", dtype=DT,
                              usecols=["CREATDE", "CREATHM", "LINKID", "PASNGSPED"]):
            k = ch[ch["LINKID"].isin(IDS)]
            k = k.assign(hour=k["CREATHM"] // 100)
            parts.append(k.groupby(["CREATDE", "hour", "LINKID"])["PASNGSPED"].agg(["sum", "count"]))
    a = pd.concat(parts).groupby(level=[0, 1, 2]).sum()
    a["spd"] = (a["sum"] / a["count"]).round(1)
    a = a.rename(columns={"count": "n"})[["spd", "n"]].reset_index().rename(columns={"CREATDE": "date"})
    a.to_csv(dst, index=False)
    print(f"{day}: 링크 {a['LINKID'].nunique():,} / {len(a):,}행 ({time.time()-t0:.0f}초)")

if __name__ == "__main__":
    for z in sorted(glob.glob(os.path.join(BASE, "*_5Min.zip"))):
        extract(z)
