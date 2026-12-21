import { invoke as tauriInvoke } from "@tauri-apps/api/core";
import {debugRequest,debugResponse,debugLog} from "./debug-log";
import {QueryCache} from "./query-cache";
const queryCache=new QueryCache();
export function setQueryPublication(stamp:string|null){queryCache.publication(stamp)}
export function invalidateQueries(){queryCache.publication(null);queryCache.clear()}
async function invoke<T>(channel:string,payload:{command:string;args:Record<string,unknown>|object}):Promise<T>{
 const ticket=debugRequest(payload.command,payload.args as Record<string,unknown>);
 try{
  if(channel==="desktop_runtime"&&(payload.command==="save"||payload.command==="update"))invalidateQueries();
  const load=()=>tauriInvoke<T>(channel,payload);
  const result=await (channel==="desktop_query"?queryCache.run(payload.command,payload.args,load,kind=>debugLog("Query cache "+kind,{command:payload.command})):load());
  debugResponse(ticket,result);return result
 }
 catch(e){debugResponse(ticket,null,e);throw e}
}
export const skills = ["Overall","Stream","Jumpstream","Handstream","Stamina","JackSpeed","Chordjack","Technical"] as const;
export type Skill = typeof skills[number];
export type Tab = "tracked" | "top" | "rated" | "dan" | "unrated";
export type Sort = "date" | "msd" | "wife" | "ssr" | "dan";
export type Side = "rc" | "ln";
export interface Rating { calculated_raw: number|null; verified_clear_raw: number|null; final_raw: number|null; final_label: string|null; final_source: string|null; best_clear?:{score_key:string;raw_dan:number;scope:string}|null }
export interface Insights {
  diet: { analyzed: number; rows: {skill: Skill; plays: number; pct: number}[] };
  rhythm: { sample: number; hours: number[]; peak_hour: number|null; peak_weekday: number|null };
  mods: { sample: number; rows: {mod: string; plays: number; pct: number}[] };
  sessions: { total: number; dated_plays: number; duration_sessions: number; avg_seconds: number|null; avg_plays: number|null; longest: {seconds: number; plays: number; day: string}|null; gap_minutes: number };
  judgements: { plays: number; events: number; max_ratio: number|null; miss_per_1k: number|null; accuracy_v1: number|null; accuracy_v2: number|null };
}
export interface Profile { profile_sha256?:string; insights?: Insights; schema: string; ui_revision?: number; avatar?: string|null; best_day?: string|null; best_day_plays?: number; longest_streak?: number; streak_start?: string|null; streak_end?: string|null; name: string; ratings: Record<Skill,number|null>; plays: number; active_days: number; selected_scores: number; final_ratings: Record<string,Rating>; published_at: string; freshness: string; metadata_coverage: number; native_rating_source: string }
export interface Play { display_simulations?: Partial<Record<Side,{counts:number[];od:number;scope:"verified"|"simulation_only"|"diagnostic"}>>; simulation_reasons?:string[]; geometry_transform?:string|null; mixed_evidence?:boolean; library_id?: string|null; art_id?: string|null; max_combo?: number|null; played_seconds?: number|null; judgments?: number[]|null; side_judgments?: Partial<Record<Side,number[]>>; dan_detail?: Partial<Record<Side,{raw:number;raw_label:string;credit?:number;credit_label?:string}>>; category?:string|null; note_count?:number|null; holds?:number|null; msds?:Record<Skill,number|null>|null; score_key: string; chart_key: string; title: string; artist: string|null; charter: string|null; difficulty: string|null; pack: string|null; date_time: string|null; rate: number; wife: number|null; wife_original?: number|null; judge_scale?: number|null; wife_grade?: string|null; dan_tiles?: string[]; dan_labels?: Partial<Record<Side,string>>; unrated_reasons?: string[]; msd: number|null; ssr: number|null; ssrs: Record<Skill,number|null>; dominant: Skill|null; rc: number|null; ln: number|null; dan: number|null; raw_dan: number|null; od: number|null; grade: string|null; status: string; reason: string|null; selected_sides: Side[]; dan_sides: Side[]; accuracy_v1: number|null; accuracy_v2: number|null; modifiers: string|null; variant_key: string|null; dan_audit: unknown }
export interface Page { items: Play[]; total: number; limit: number; offset: number }
export type SimulationStatus = "all"|"simulated"|"diagnostic_simulated"|"diagnostic_pending"|"pending"|"invalid"|"failed"|"unavailable_chart"|"simulated_ambiguous_variant";
export interface PlayQuery { status?: SimulationStatus; tab: Tab; sort: Sort; direction: "asc"|"desc"; skill: Skill; side: Side; query: string; limit: number; offset: number }
export const getProfile = () => invoke<Profile>("desktop_query",{command:"profile",args:{}});
export const getPlays = (args: PlayQuery) => invoke<Page>("desktop_query",{command:"plays",args});
export const getScore = (score_key:string) => invoke<Play>("desktop_query",{command:"score",args:{score_key}});
export interface ScoreChartDifficulty {complete:boolean;reason?:string;category?:string;rate?:number;od?:number;od_source?:"published_simulation_od"|"current_chart_reference_od";rc?:LibraryDanHalf|null;ln?:LibraryDanHalf|null;production_rating_changed:false}
export const getScoreChartDifficulty=(score_key:string)=>invoke<ScoreChartDifficulty>("desktop_query",{command:"score_chart_difficulty",args:{score_key}});
export type RegularSkill="jack"|"tech"|"speed"|"stamina";
export interface RegularSkillRating {skill:RegularSkill;rating:Rating|null;unique_clears:number|null;primary_clears:number;counted:number;ignored_strays:number}
export interface RegularRatingDetails {name:string;rating:Rating|null;headline_method:string|null;skills:RegularSkillRating[];skill:RegularSkill|null;items:Play[]}
export const getRegularRating=(skill:RegularSkill|null=null)=>invoke<RegularRatingDetails>("desktop_query",{command:"regular_rating",args:{skill}});

export interface LibraryDanHalf {family:string;raw_dan:number;label:string|null;variant?:string|null;display_name?:string|null;boundary?:unknown}
export interface LibraryDan {category:string;rice:LibraryDanHalf|null;ln:LibraryDanHalf|null;primary:LibraryDanHalf|null;od:number;od_source:string;msds:Record<string,number>;tiles:string[];tile_reason?:string|null;candidate_sides:string[]}
export interface Chart {msd_engine?:"native527";msd_comparison?:string;msd_reason?:string|null;msd_timing?:string|null;ssr_geometry_timing?:string|null;msd_source_evidence?:string;msd_max_abs_error?:number|null;analysis?:LibraryDan|null;analysis_rate?:number; chart_id:string; chart_key:string; title:string; artist:string|null; charter:string|null; difficulty:string|null; pack:string|null; msd:number|null; msds:Record<Skill,number|null>|null; dominant:Skill|null; plays:number }
export interface ChartPage {items:Chart[];total:number;limit:number;offset:number}
export const getCharts=(args:{query:string;skill:Skill;played:string;sort:string;direction:string;limit:number;offset:number;min_msd?:number;max_msd?:number})=>invoke<ChartPage>("desktop_query",{command:"charts",args});
export const getHistory=(chart_id:string,sort:string,offset:number)=>invoke<Page>("desktop_query",{command:"history",args:{chart_id,sort,offset,limit:20}});
export const getArt=(chart_id:string,size:"small"|"large")=>invoke<string|null>("desktop_query",{command:"artwork",args:{chart_id,size}});

export interface HistoryPoint {date:string;ratings:Record<string,number|null>;labels?:Record<string,string|null>;changes:{score_key:string;side?:Side;replaces_score_key?:string|null}[];selected:number;added?:number}
export interface Progression {dan:{points:HistoryPoint[];undated:number;terminal_matches_current:boolean;policy:string;current:Record<string,Rating>};native:{points:HistoryPoint[];undated:number;calc_version:number|null;reference_calc_version:number;terminal_delta:Record<string,number|null>;terminal_matches_current:boolean;current:Record<string,number|null>;eligible_dated_scores:number;policy:string}}
export const getProgression=()=>invoke<Progression>("desktop_query",{command:"progression",args:{}});

export interface ClearAttempt {score_key:string|null;score_available:boolean;reference_id:string;name:string|null;title:string|null;date_time:string|null;art_id:string|null;version:string|null;status:string;accuracy:number|null;bar:number|null;credit:number|null;rate:number|null;required_rate:number|null;relative_rate:number|null;reference_od:number|null;reference_hp:number|null;ordinary_od:number|null;currency:string|null;scope:string|null;relation:string|null;registration:string|null;reason:string|null;registry_verified:boolean}
export interface ClearReference {id:string;name:string;version:string|null;registration:string|null;loaded:boolean|null;reference_od:number|null}
export interface ClearGroup {category:string;level:string;status:string;attempts:ClearAttempt[];references:ClearReference[];best:ClearAttempt|null;versions?:string[];clear_versions?:string[]}
export interface ClearSection {evaluated:boolean;catalog_complete:boolean;groups:ClearGroup[];pending:ClearAttempt[];issues:string[];headline:Record<string,{highest_clear:string|null;higher_near_clear:string|null}>;unique_clear_scores?:number;clear_credentials?:number}
export interface Clears {reform:ClearSection;registry:ClearSection;final:Record<string,Rating>;published_at:string}
export const getClears=()=>invoke<Clears>("desktop_query",{command:"clears",args:{}});

export interface Contribution {score_key:string;date_time:string;before:number;after:number;gain:number;play:Play|null}
export interface Contributions {mode:"dan"|"native";axis:string;start:string;end:string;before:number|null;after:number|null;positive_count:number;negative_count:number;unrated_transitions:number;items:Contribution[];policy:string}
export const getContributions=(mode:"dan"|"native",axis:string,start:string,end:string)=>invoke<Contributions>("desktop_query",{command:"contributions",args:{mode,axis,start,end}});

export interface DesktopSettings {mina_engine:"legacy"|"native527";mina527_cache:boolean;mina527_sha256:string;bundled?:boolean;bundled_theory?:string;seed_report?:string;root:string;profile:string;index:string;state:string;engine:string;upstream:string;manifest:string;reform_catalog:string;reform_sha256:string;verified_references:string;theory:string;source_dirs:string[];auto_update:boolean;update_on_startup:boolean;thumbnails:boolean;backgrounds:boolean;minimize_to_tray:boolean;verified_practice:boolean;fast_metadata:boolean;cache_mib:number;workers:number;cpu_limit:number;process_priority:"idle"|"below_normal"|"normal";last_report?:string}
export interface RuntimeStatus {experimental?:boolean;monitor?:{state:string;detail:string;checked_at?:string;trigger?:string;queued?:boolean};busy:boolean;blockers:string[];published:{name:string;published_at:string;profile_sha256:string;native_profile?:string;plays:number}|null;preferences:Pick<DesktopSettings,"thumbnails"|"backgrounds"|"auto_update"|"update_on_startup"|"minimize_to_tray"|"cache_mib">;update:{state:string;stage:string;done?:number|null;total?:number|null;error?:string;delta?:Record<string,number>;finished?:string;log?:string;warning?:string;timings?:Record<string,number>;rating_shadow?:NativeRatingShadow|null}}
export const runtimeStatus=()=>invoke<RuntimeStatus>("desktop_runtime",{command:"status",args:{}});
export const runtimeSettings=()=>invoke<DesktopSettings>("desktop_runtime",{command:"settings",args:{}});
export interface NativeMinaStatus {selected:"legacy"|"native527";effective_production_engine:"legacy";available:boolean;trusted:boolean;engine_path?:string;engine_sha256?:string|null;pinned_sha256?:string;engine_error?:string;cache_error?:string;cache_path?:string;cache_enabled:boolean;cache_file_bytes:number;cache_max_entries?:number;cache_max_payload_bytes?:number;protocol?:string;normalizer?:string;production_enabled:false}
export interface NativeMinaProbe {passed:boolean;engine_sha256:string;info:{calc_version:number;binding_revision:string};row_count:number;cache:{hits:number;misses:number;processes:number;requests:number}|null;cache_state:{entries:number;file_bytes:number}|null;results:{mode:string;rows:{values:Record<Skill,number>}[]}[];production_enabled:false}
export const nativeMinaStatus=()=>invoke<NativeMinaStatus>("desktop_runtime",{command:"native_mina_status",args:{}});
export const nativeMinaProbe=()=>invoke<NativeMinaProbe>("desktop_runtime",{command:"native_mina_probe",args:{}});
export interface NativeRatingShadow {passed:boolean;reason?:string;production_rating_changed:false;production_admission?:false;display_admission?:boolean;verified_display?:boolean;live_pb_identity_proven:boolean;selected_score_counts?:number[];baseline?:{saved:Record<Skill,number>;reconstructed:Record<Skill,number>;max_abs_error:number;tolerance:number;scores:number;selection_variants:number;profile_sha256:string}}
export const nativeRatingShadow=()=>invoke<NativeRatingShadow>("desktop_runtime",{command:"native_rating_shadow",args:{}});
export const nativeRatingVerified=()=>invoke<NativeRatingShadow>("desktop_runtime",{command:"native_rating_verified",args:{}});
export const nativeMinaClear=()=>invoke<{cleared:boolean;entries_removed:number}>("desktop_runtime",{command:"native_mina_clear",args:{}});
export const discoverEtterna=(root:string)=>invoke<{roots:string[];root:string;profiles:string[];names:Record<string,string>;cache:boolean}>("desktop_runtime",{command:"discover",args:{root}});
export const saveSettings=(args:Partial<DesktopSettings>)=>invoke<{saved:boolean;blockers:string[]}>("desktop_runtime",{command:"save",args});
export const updateProfile=()=>invoke<{accepted:boolean;reason?:string}>("desktop_runtime",{command:"update",args:{}});

export interface NativeJudgments {counts:(number|null)[];normalized:(number|null)[];held:number|null;let_go:number|null;hold_missed:number|null;mines:number|null;wife:number|null;wife_version:number|null;judge_scale:number|null}
export type JudgmentEvent=[row:number,offset:number|null,lane:number,kind:number,points:number];
export interface VerifiedOffsetStats {hits:number;median_ms:number;sd_ms:number}
export interface WifeSensitivityPoint {shift_ms:number;accuracy:number;delta_pp:number}
export interface JudgmentDetail {execution?:{state:string;chart_heads?:number;recorded_heads?:number;missing_heads?:number;coverage?:number;reconstructed_chart_accuracy?:number;error_pp?:number};evidence?:{judgments:string;offsets:string;wife3:string;reconciliation?:string[];wife3_reason?:string};wife3_j4?:{status:string;reconstructed_j4:number;saved_ssr_norm_percent:number;error_pp:number;sensitivity_unavailable?:string;sensitivity?:{points:WifeSensitivityPoint[];best_grid:WifeSensitivityPoint;best_refined?:WifeSensitivityPoint;median_center:WifeSensitivityPoint;at_search_boundary:boolean}};offset_summary?:{policy:string;overall:VerifiedOffsetStats;by_lane:(VerifiedOffsetStats|null)[];excluded_miss_or_sentinel:number}|null;native:NativeJudgments|null;events:JudgmentEvent[];complete:boolean;reason:string|null;manip?:{policy:string;samples:[number,number,number][];source?:"published_variant"|"current_unique_chart";reason?:string|null}}
export const getJudgments=(score_key:string)=>invoke<JudgmentDetail>("desktop_query",{command:"judgments",args:{score_key}});

export interface DanEvent {index:number;lane:number;kind:string;judgment:number;offset:number;time:number;note_time:number;start_ms:number;end_ms:number|null;head_offset:number|null;tail_offset:number|null;release_time:number|null;tail_time:number|null;release_evidence?:"matched"|"unavailable"|"before_head"|"unmatched"|"not_applicable";recorded_release_offset?:number|null;timeout:boolean;held_at_timeout:boolean;body_break:number|null}
export interface DanJudgmentDetail {complete:boolean;reason?:string;events?:DanEvent[];mode?:string;counts?:number[];od?:number;rate?:number;accuracy_v1?:number;accuracy_v2?:number}
export const getDanJudgments=(score_key:string,side:Side)=>invoke<DanJudgmentDetail>("desktop_query",{command:"dan_judgments",args:{score_key,side}});

export type LibraryOptions={engine?:"native527";skill:Skill;min_msd:number;max_msd:number;min_rate:number;max_rate:number;step:number;sample_limit?:number};
export interface LibraryStatus {matching_rates?:number;exact_cache_match?:number;differs_from_cache?:number;missing_reference?:number;engine_cache_hits?:number;engine_cache_misses?:number;state:string;options?:LibraryOptions;done?:number;total?:number;cached?:number;calculated?:number;failed?:number;charts?:number;elapsed_seconds?:number;message?:string;last_error?:string;missing_msd?:number;compute_seconds?:number;evaluations_per_second?:number}
export interface LibraryPreview {matching_rates?:number;cached_charts?:number;charts:number;combinations:number;inventory:number;missing_msd:number;cached:number;missing:number;options:LibraryOptions}
export const libraryStatus=()=>invoke<LibraryStatus>("desktop_runtime",{command:"library_status",args:{}});
export const libraryPreview=(args:LibraryOptions)=>invoke<LibraryPreview>("desktop_query",{command:"library_preview",args});
export const libraryAction=(action:"start"|"pause"|"resume"|"cancel",args:LibraryOptions|Record<string,never>={})=>invoke<{accepted:boolean}>("desktop_runtime",{command:"library_"+action,args});
export const getAnalyzedCharts=(args:{query:string;skill:Skill;played:string;sort:string;direction:string;limit:number;offset:number;rate:number;category:string;tile:string;msd_engine?:"native527";min_msd?:number;max_msd?:number})=>invoke<ChartPage&{inventory_ready:boolean}>("desktop_query",{command:"library_charts",args});

export interface ModelCell {lower:number;upper:number;maps:number;observations:number;observed_min:number;observed_max:number;q25:number|null;median:number|null;q75:number|null;confidence:string}
export interface ModelPool {observations:number;maps:number;anchor:number|null;anchor_maps:number;curve:ModelCell[];by_rate:Record<"slow"|"base"|"fast",ModelCell[]>;credited_maps?:number}
export interface PersonalModel {policy:string;as_of:string|null;recent_days:number;half_life_days:number;total_plays:number;linked_plays:number;eligible_dated_plays:number;recent_plays:number;native_observations:number;dan_side_observations:number;native:Record<Skill,ModelPool>;dan:Record<string,ModelPool>;pb_combinations:number}
export interface ParityRow {title:string;chart_id:string;rate:number;category:string;score_key:string;score_raw:number;library_raw:number|null;score_tiles:string[];library_tiles:string[];state:string;reason:string}
export interface LibraryParity {sample_limit:number;counts:Record<string,number>;rows:ParityRow[];reason:string|null;comparable:number}
export const getPersonalModel=()=>invoke<PersonalModel>("desktop_query",{command:"personal_model",args:{}});
export const getLibraryParity=()=>invoke<LibraryParity>("desktop_query",{command:"library_parity",args:{limit:80}});

export interface RecommendationOptions {tab:"training"|"pb"|"ssr_gain"|"dan_gain";mode:"native"|"dan";pool:string;level:"comfortable"|"progressive"|"challenge";min_rate:number;max_rate:number;min_increase:number;max_increase:number;played:"all"|"played"|"unplayed";pb_mode:"same"|"faster";query:string;limit:number;offset:number;gain_depth?:"quick"|"deep";gain_model?:"dominant"|"selected"|"hybrid"|"expected";expected_distribution?:"global"|"logit"|"local_recent";expected_depth?:"quick"|"balanced"|"deep"|"adaptive";expected_group?:boolean;expected_accuracy?:"v3"|"continuous";expected_playability?:"unrestricted"|"comfort"|"balanced"|"challenge";expected_max_msd?:number;expected_max_jack?:number;gain_geometry?:"auto"|"exact"}
export interface Recommendation {expected?:{playability?:{keys:number;effective_keys:number;observed_share:number;accuracy_threshold:number;witnesses:number};accuracy_source?:"v3"|"continuous";support_maps?:number;mode:string;scenarios:number;p10:number;p90:number;pb_accuracy:number|null;pb_mass:number|null;positive_gain_mass:number;negative_gain_mass:number;min_gain:number;max_gain:number;unsupported_mass:number};chart:Chart&{known_chart_key?:boolean};difficulty:number;anchor:number|null;delta:number|null;estimate:(Pick<ModelCell,"maps"|"q25"|"median"|"q75"|"confidence"|"observed_min"|"observed_max">&{hybrid_weight?:number;hybrid_components?:"both"|"dominant_only";overall_maps?:number;dominant_maps?:number;overall_median?:number;dominant_median?:number})|null;reason:string;estimate_skill?:string;estimate_difficulty?:number;target_accuracy?:number;potential?:number|null;rating_gain?:number;rating_before?:number;rating_after?:number;gain_axes?:Record<Skill,number>;rating_before_axes?:Record<Skill,number>;rating_after_axes?:Record<Skill,number>;potential_ssrs?:Record<Skill,number>;effective_goal?:number;previous_goal?:number|null;pb:{score_key:string;rate:number;accuracy:number;date_time:string|null;age_days:number|null;attempts:number;gain:number|null}|null}
export interface RecommendationPage {policy:string;items:Recommendation[];total:number;limit:number;offset:number;anchor:number|null;anchor_maps:number;pool_maps:number;reason:string|null;as_of:string|null;cap:number;capped:boolean;requested_rates:number[];available_rates:number[];gain_axis?:string;gain_policy?:string;gain_baseline?:number|null;gain_saved?:number|null;gain_budget?:number;gain_evaluated?:number;gain_candidates?:number;gain_skipped?:number;gain_truncated?:boolean;gain_time_truncated?:boolean;gain_preliminary_evaluated?:number;gain_warning?:string|null;gain_engine?:"native527";gain_grid_charts?:number;gain_inventory_charts?:number;gain_geometry_state?:string;gain_grid_diagnostics?:Record<string,number>;gain_geometry_policy?:string;gain_baseline_proof?:{max_abs_error:number;tolerance:number;scores:number;selection_variants:number;source:string};gain_diagnostics?:Record<string,number>;gain_elapsed_seconds?:number}
export const getRecommendations=(args:RecommendationOptions)=>invoke<RecommendationPage>("desktop_query",{command:"recommended",args});

export type HealthReport={schema:string;ok:boolean;checks:{code:string;status:"ok"|"warning"|"error"}[];counts:Record<string,number>;elapsed_ms:number};
export const snapshotHealth=()=>invoke<HealthReport>("desktop_query",{command:"health",args:{}});
export const exportHealth=()=>invoke<{report:HealthReport;path:string}>("desktop_query",{command:"export_health",args:{}});

export function sessionRequest<T>(args:object={}) {
  return invoke<T>("desktop_runtime", {command:"r33_session", args});
}
