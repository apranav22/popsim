export type Answer = 'Available' | 'Blocked' | 'Unknown'
// language: the route's own instructions state language support (policy_catalog.LANGUAGE_SUPPORT)
export type Check = {key:string, field:string, evidence:string, language?:boolean}
export type Graph = {op:'all', checks:Check[], routes:{op:'any',checks:Check[]}, unresolved:boolean}
// Household fact (PopSim access_v2): Blocked = limited-English household (ACS LNGI 2).
export const ENGLISH = 'English'
// Patch prefix: "add language support to <route>" instead of "make <route> available to everyone".
export const LANGUAGE_PATCH = 'Language support · '
// Mirrors policy_catalog.LANGUAGE_SUPPORT for records compiled in the browser (offline snapshot).
export const LANGUAGE_SUPPORT = /\b(?:\d+\s+languages|interpret\w*|translat\w*|(?:other|multiple|many) languages|in your (?:preferred |own )?language)\b/i
const both = (a:Answer, b:Answer):Answer => a === 'Blocked' || b === 'Blocked' ? 'Blocked' : a === 'Unknown' || b === 'Unknown' ? 'Unknown' : 'Available'

// language: model an English-only route as unusable for limited-English households.
export function evaluate(graph:Graph, access:Record<string,Answer>, routes:string[], patch='', language=false){
  const active=graph.routes.checks.filter(node=>routes.includes(node.key))
  const attempts=active.map(node=>{
    if(node.key===patch)return {key:node.key,value:'Available' as Answer}
    const reach=access[node.key]||'Unknown'
    const supported=node.language||patch===LANGUAGE_PATCH+node.key
    return {key:node.key,value:language&&!supported?both(reach,access[ENGLISH]||'Unknown'):reach}
  })
  const route:Answer=attempts.some(node=>node.value==='Available')?'Available':
    attempts.length && attempts.every(node=>node.value==='Blocked')?'Blocked':'Unknown'
  const stages=[...graph.checks.map(node=>({key:node.key,value:access[node.key]||'Unknown'})),
    ...(graph.unresolved?[{key:'Document requirement needs review',value:'Unknown' as Answer}]:[]),
    {key:'Reach an application route',value:route}]
  const blockers=stages.filter(node=>node.value==='Blocked').map(node=>node.key)
  const firstOpen=stages.find(node=>node.value!=='Available')
  const status:Answer=blockers.length?'Blocked':firstOpen?'Unknown':'Available'
  return {status,blockers,first:firstOpen?.value==='Blocked'?firstOpen.key:undefined,stages,attempts}
}
