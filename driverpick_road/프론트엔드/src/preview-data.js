import { SAMPLE_PLACES, LOOP_PLACES } from './config/driveOptions'
import rawPoi from './data/preview-poi.json'
import rawParking from './data/preview-parking.json'
import model from './data/preview-forecast.json'
import createPOI from './utils/preview-poi.js'
import createParking from './utils/preview-parking.js'

const search = createPOI(rawPoi);
const parking = createParking(rawPoi,rawParking,model);
export const localPlaces = [...SAMPLE_PLACES,...LOOP_PLACES,...rawPoi.map(p=>({id:p.poi_id,name:p.name,address:p.address,position:[p.lat,p.lon]}))];

export function findRoutePlaces(route,prefs) {
  if (!route?.coords?.length) return {places:[],parking_on_route:[]};
  const routeLonLat = route.coords.map(([lat,lon])=>[lon,lat]);
  const recognized = [...new Set(prefs.filter(key=>['water','forest','leisure','straight','curve','quiet'].includes(key)))];
  // The previous data engine requires at most two non-conflicting preferences.
  const chosen = recognized.includes('straight')&&recognized.includes('curve') ? recognized.filter(p=>p!=='curve').slice(0,2) : recognized.slice(0,2);
  try { return parking({route:routeLonLat,preferences:chosen,radius_m:700},Date.now()); }
  catch { return {places:search({route:routeLonLat,radius_m:700}).places,parking_on_route:[]}; }
}

