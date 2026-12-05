(function(){
  var nav=document.getElementById('siteNav');
  var toggle=document.getElementById('menuToggle');
  var closeBtn=document.getElementById('navClose');
  var overlay=document.getElementById('navOverlay');
  if(!nav||!toggle) return;
  function openNav(){ nav.classList.add('open'); toggle.setAttribute('aria-expanded','true'); document.body.style.overflow='hidden'; }
  function closeNav(){ nav.classList.remove('open'); toggle.setAttribute('aria-expanded','false'); document.body.style.overflow=''; }
  toggle.addEventListener('click', function(){ nav.classList.contains('open') ? closeNav() : openNav(); });
  if(closeBtn) closeBtn.addEventListener('click', closeNav);
  if(overlay) overlay.addEventListener('click', closeNav);
  window.addEventListener('resize', function(){ if(window.innerWidth>960) closeNav(); });
})();
